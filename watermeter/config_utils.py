"""
Config utilities with comment preservation using ruamel.yaml.

This module provides YAML handling that preserves comments and formatting
when loading and saving configuration files.
"""

import copy
import json
import logging
import os
import re
from io import StringIO
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional, Union
from urllib.parse import unquote_plus, urlsplit

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, SingleQuotedScalarString

from . import config_check, config_store
from .config_store import config_lock
from .recognition import RecognitionHangs

logger = logging.getLogger(__name__)


def get_yaml() -> YAML:
    """New YAML instance configured for comment preservation.

    Never share one: after a failed load or dump it keeps state that makes it misread the next document.
    """
    instance = YAML()
    instance.preserve_quotes = True
    instance.indent(mapping=2, sequence=4, offset=2)
    instance.width = 120  # Line width before wrapping
    return instance


def load_config(path: Union[str, Path]) -> CommentedMap:
    """
    Load a YAML config file, preserving comments.

    Args:
        path: Path to the config file

    Returns:
        CommentedMap with the config data (comments preserved)

    Raises:
        ValueError: the file is not valid YAML. The message has the position only, because the parser's own
            message can quote stored values and callers log it or return it to the browser.
    """
    return _parse(config_store.read_text(path), Path(path).name, get_yaml().load)


def load_config_and_version(path: Union[str, Path]) -> tuple[CommentedMap, str]:
    """load_config() and the version of exactly this content, see config_version()."""
    text, version = config_store.read_text_and_version(path)
    return _parse(text, Path(path).name, get_yaml().load), version


def config_version(path: Union[str, Path]) -> Optional[str]:
    """Opaque value that changes with every save of the file. None if it cannot be read."""
    return config_store.read_version(path)


class ConfigUnreadable(ValueError):
    """The config file cannot be read as YAML. The message quotes nothing of it."""


def describe_error(exc: Exception) -> str:
    """Text of an unexpected error for the log and the browser, after work with the config or the camera address.

    Only messages that are known not to quote values are used, of any other error the type.
    """
    return str(exc) if isinstance(exc, (OSError, ConfigUnreadable, SecretError, RecognitionHangs)) else type(exc).__name__


def _parse(text: str, name: str, load: Callable[[str], Any]) -> Any:
    try:
        config = load(text)
    except (YAMLError, yaml.YAMLError) as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        raise ConfigUnreadable(f"{name} is not valid YAML{where}") from None
    except Exception as exc:  # a tag such as !!int on other text; the message quotes the value
        raise ConfigUnreadable(f"{name} contains a value that cannot be read ({type(exc).__name__})") from None
    if isinstance(config, dict) and "aiote" in config:
        logger.warning(
            "Config section 'aiote' is deprecated and ignored; "
            "use images.src / images.timeout / images.fetch_delay instead"
        )
    return config


def load_runtime_config(path: Union[str, Path]) -> Dict[str, Any]:
    """
    Load the config for the running service: a plain dict in which the MQTT login is resolved.

    Every start and reload uses this function. Never save its result, the references would be lost.

    Only the MQTT username and password can reference environment variables. Other fields are shown on pages, in
    logs or on MQTT, where a reference would reveal any variable to whoever may edit the config.

    A setting that the service cannot use counts as missing and is named in the log, see config_check.

    Raises:
        ConfigUnreadable: the file cannot be read, is not valid YAML or has no settings.
    """
    name = Path(path).name
    try:
        text = config_store.read_text(path)
    except OSError as exc:
        raise ConfigUnreadable(f"{name} cannot be read: {exc.strerror}") from exc
    except UnicodeDecodeError:  # its message quotes the content
        raise ConfigUnreadable(f"{name} is not a text file in UTF-8") from None
    config = _parse(text, name, yaml.safe_load)
    if not isinstance(config, dict):
        raise ConfigUnreadable(f"{name} is empty or has no sections")
    config, unusable = config_check.check(config, CONFIG_SCHEMA)
    for entry in unusable:
        logger.warning(f"{name}: {entry.message}")
    mqtt = _section(config, "mqtt")
    for note in login_notes(mqtt):
        logger.warning(note)
    resolved = {
        field: resolve_env_vars(mqtt[field])
        for field in CREDENTIALS
        if _env_names(mqtt.get(field)) and not _foreign_names(mqtt[field])
    }
    if resolved:
        config["mqtt"] = {**mqtt, **resolved}  # a copy: an alias can show the same section in another place
    return config


def resolve_env_vars(value: Any) -> Any:
    """Replace ${VAR_NAME} patterns with environment variable values.

    Unset variables keep their ${VAR_NAME} syntax intact.
    Works recursively on dicts and lists.
    """
    if isinstance(value, str):
        return re.sub(
            r"\$\{(\w+)\}",
            lambda m: os.environ.get(m.group(1), m.group(0)),
            value,
        )
    if isinstance(value, dict):
        return {k: resolve_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve_env_vars(v) for v in value]
    return value


def save_config(config: CommentedMap, path: Union[str, Path]) -> None:
    """
    Save a config to a YAML file, preserving comments. After an error the old file is unchanged.

    To change an existing config use update_config() or rewrite_config(), which also hold the lock while loading.

    Args:
        config: The config data (CommentedMap)
        path: Path to save to
    """
    config_store.write_text(path, dump_config_string(config))
    logger.info(f"Config saved to {path}")


def load_config_string(yaml_string: str) -> CommentedMap:
    """
    Load config from a YAML string, preserving comments.

    Args:
        yaml_string: YAML content as string

    Returns:
        CommentedMap with the config data
    """
    return get_yaml().load(StringIO(yaml_string))


def dump_config_string(config: CommentedMap) -> str:
    """
    Dump config to a YAML string, preserving comments.

    Args:
        config: The config data (CommentedMap)

    Returns:
        YAML string with comments preserved
    """
    stream = StringIO()
    get_yaml().dump(config, stream)
    return stream.getvalue()


def update_config(path: Union[str, Path], updater) -> "CommentedMap":
    """
    Load config, apply updater function, save, and return the updated config.

    The updater receives the CommentedMap and mutates it in-place.
    Comments and formatting are preserved. Parallel changes wait for each other.

    Args:
        path: Path to the config file
        updater: Callable that receives the config and mutates it

    Returns:
        The updated config (CommentedMap)
    """

    def build(config: CommentedMap) -> CommentedMap:
        fill_empty_sections(config)
        updater(config)
        return config

    return rewrite_config(path, build)


def fill_empty_sections(config: Any, schema: Optional[Dict[str, Any]] = None) -> None:
    """Turn sections without content (``detection:``) into empty mappings, so that a page can add settings to them."""
    for key, part in (schema or CONFIG_SCHEMA)["properties"].items():
        if part.get("type") == "object" and isinstance(config, dict) and key in config:
            if config[key] is None:
                config[key] = CommentedMap()
            fill_empty_sections(config[key], part)


def rewrite_config(
    path: Union[str, Path], build: Callable[[Any], CommentedMap], repair: bool = False
) -> CommentedMap:
    """
    Save the config that ``build`` makes from the stored one, and return it.

    Args:
        path: Path to the config file
        build: Gets the stored config and returns the one to save. If it raises, nothing is saved.
        repair: Also replace a missing file (build gets {}) or an unreadable one (build gets None)
    """
    with config_lock:
        config = build(load_stored(path) if repair else load_config(path))
        save_config(config, path)
        return config


def load_stored(path: Union[str, Path]) -> Any:
    """The stored config, {} if there is none, None if there is one that cannot be read."""
    try:
        return load_config(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None


MIN_REFRESH_S, MAX_REFRESH_S, DEFAULT_REFRESH_S = 2, 60, 5


def is_refresh_interval(value: Any) -> bool:
    """Whether Home may refresh at this interval: a whole number of seconds within the limits."""
    return isinstance(value, int) and not isinstance(value, bool) and MIN_REFRESH_S <= value <= MAX_REFRESH_S


def refresh_interval(config: Dict[str, Any]) -> int:
    """Seconds between two refreshes of Home. An unusable value counts as the default, so Home never stands still."""
    dashboard = config.get("dashboard")
    value = dashboard.get("auto_refresh_interval") if isinstance(dashboard, dict) else None
    return int(value) if is_refresh_interval(value) else DEFAULT_REFRESH_S


def refresh_setting(config: Dict[str, Any]) -> Dict[str, Any]:
    """The interval in use for the Config page, and whether the configured value could be used.

    An unusable value itself is not returned: through a YAML alias it could be any other value of the file.
    """
    dashboard = config.get("dashboard")
    configured = dashboard.get("auto_refresh_interval") if isinstance(dashboard, dict) else None
    return {"seconds": refresh_interval(config), "usable": configured is None or is_refresh_interval(configured)}


def validate_config(yaml_string: str) -> Dict[str, Any]:
    """
    Validate a YAML config string.

    Args:
        yaml_string: YAML content to validate

    Returns:
        Dict with 'valid' (bool) and 'error' (str or None)
    """
    try:
        config = load_config_string(yaml_string)

        # Basic structure validation
        required_sections = ["images", "mqtt", "inference"]
        missing = [s for s in required_sections if s not in config]

        if missing:
            return {
                "valid": False,
                "error": f"Missing required sections: {', '.join(missing)}",
                "missing": missing,
            }

        return {"valid": True, "error": None}

    except Exception as e:
        return {"valid": False, "error": str(e)}


class UnusableSettings(ValueError):
    """The service could not use the config. The message is meant for the user and quotes no value."""


def unusable_settings(config: Any) -> list[config_check.Unusable]:
    """Settings of a stored or submitted config that the service cannot use, as the service will read the file.

    Raises:
        SecretError: the service could not read the file at all.
    """
    return config_check.check(_as_service(config), CONFIG_SCHEMA)[1]


def refuse_unusable_settings(config: Any) -> None:
    """Raise if the service could not use a setting. Only for the editor: other pages change single, checked settings
    and must work while an old unusable value is in the file."""
    unusable = unusable_settings(config)
    if unusable:
        raise UnusableSettings(f"These settings cannot be used: {'; '.join(map(str, unusable))}")


# ── Secrets ───────────────────────────────────────────────────────────────
# Stored secrets are write-only: redact() runs before config leaves the server, restore() before it is saved.

# Stands for a stored secret in everything the server returns. Made of characters that need no quoting in YAML or
# in a URL, and unlikely enough as a real password to be refused as a value.
SECRET_PLACEHOLDER = "__stored_secret__"

# (section, key) -> how the value is hidden: as a whole, or only the credentials inside a URL.
SECRET_PATHS = {("mqtt", "password"): "value", ("images", "src"): "url"}

# Broker values that count as not set: empty, or the one in the shipped config.yaml
NO_BROKER = ("", "192.168.x.x")

# Fields of the mqtt section that can reference environment variables
CREDENTIALS = ("username", "password")

_ENV_REFERENCE = re.compile(r"\$\{\w+\}")
# URL parameters that are shown. Every other value is hidden: cameras use too many names for credentials to list them.
_HARMLESS_NAMES = frozenset(
    "size width height w h channel ch camera cam resolution res quality compression fps format fmt type stream "
    "rotate rotation mirror flip brightness contrast cmd action timestamp".split()
)
_HARMLESS_VALUE = re.compile(r"[\w.,-]*", re.ASCII)
_URL_PARTS = re.compile(r"(?P<scheme>(?:[^:/?#]+:)?//)(?P<authority>[^/?#]*)(?P<rest>.*)", re.DOTALL)
_URL_SEPARATORS = re.compile(r"([/;?&#])")
_DEFAULT_PORTS = {"http": 80, "https": 443}


class SecretError(ValueError):
    """A placeholder cannot be replaced by a stored secret. The message is meant for the user."""


class PasswordRequired(SecretError):
    """Entering the MQTT password again solves it."""


def is_env_reference(value: Any) -> bool:
    """True for a value that is only a ${VAR} reference, which is not itself secret."""
    return isinstance(value, str) and _ENV_REFERENCE.fullmatch(value) is not None


def _is_hidden(value: Any) -> bool:
    return value is not None and value != "" and not is_env_reference(value)


def _is_well_formed(url: str) -> bool:
    """False if credentials could sit outside the user info, for example after an unescaped '/' in a password."""
    if any(char < " " or char == "\x7f" for char in url):  # urlsplit drops some of them, _split_url does not
        return False
    try:
        parts = urlsplit(url)
        parts.port  # raises for a port that is not a number
    except ValueError:
        return False
    return "@" not in parts.path + parts.query + parts.fragment


def _split_url(url: str) -> tuple[str, list[str], str, list[str]]:
    """Split into scheme, user info parts, host, and the rest as text pieces with the separators between them."""
    match = _URL_PARTS.fullmatch(url)
    scheme, authority, rest = match.group("scheme", "authority", "rest") if match else ("", "", url)
    userinfo, at, host = authority.rpartition("@")
    return scheme, userinfo.split(":", 1) if at else [], host, _URL_SEPARATORS.split(rest)


def _join_url(scheme: str, userinfo: list[str], host: str, pieces: list[str]) -> str:
    return scheme + (":".join(userinfo) + "@" if userinfo else "") + host + "".join(pieces)


def _hidden_parameters(pieces: list[str]) -> Iterator[tuple[int, tuple[bool, str], str]]:
    """Yield (index, (behind the path, name), value) of every piece of a URL whose value must not be shown.

    A piece without a name (``?TOKEN``) has the name "" and is hidden as a whole. Plain path segments are shown,
    name=value text in the path is treated like a query parameter.
    """
    in_query = False
    for i, piece in enumerate(pieces):
        if i % 2:  # a separator
            in_query = in_query or piece in "?#"
            continue
        if not piece or is_env_reference(piece) or not (in_query or "=" in piece or "%3d" in piece.lower()):
            continue
        name, _, value = piece.partition("=")
        if not value.strip("="):  # no value: the text itself can be the secret, base64 ends with "="
            yield i, (in_query, ""), piece
        elif is_env_reference(value):
            continue
        elif unquote_plus(name).lower() not in _HARMLESS_NAMES or not _HARMLESS_VALUE.fullmatch(value):
            yield i, (in_query, name), value


def mask_url(url: Any, mask: str = "***") -> str:
    """Return the URL with user info and all parameters not known to be harmless replaced, for logs and messages.

    A URL that cannot be parsed reliably is masked as a whole.
    """
    url = "" if url is None else str(url)
    if not _is_well_formed(url):
        return mask
    scheme, userinfo, host, pieces = _split_url(url)
    for i, (_, name), _value in list(_hidden_parameters(pieces)):
        pieces[i] = f"{name}={mask}" if name else mask
    return _join_url(scheme, [mask if _is_hidden(part) else part for part in userinfo], host, pieces)


def redact_url(url: Any) -> str:
    """Like mask_url, with the placeholder that restore_url understands."""
    return mask_url(url, SECRET_PLACEHOLDER)


def _url_server(url: str) -> Optional[tuple]:
    try:
        parts = urlsplit(url)
        return parts.scheme, parts.hostname, parts.port or _DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None


def restore_url(submitted: str, stored: Any) -> str:
    """Replace placeholders in a submitted camera URL by the credentials of the stored one.

    Raises:
        SecretError: nothing is stored for a placeholder, or the URL points at another server.
    """
    if SECRET_PLACEHOLDER not in submitted:
        return submitted
    if stored and submitted == redact_url(stored):
        return stored  # the stored object, so the quoting in the file stays too
    missing = SecretError(
        f"The camera URL contains the placeholder {SECRET_PLACEHOLDER}, but no stored value belongs there. "
        "Enter the real value."
    )
    if not stored or not _is_well_formed(str(stored)) or not _is_well_formed(submitted):
        raise missing
    if _url_server(submitted) != _url_server(str(stored)):
        raise SecretError(
            "The stored camera credentials are only used for the saved address. "
            "Enter the credentials again to use another camera address."
        )

    scheme, userinfo, host, pieces = _split_url(submitted)
    _, stored_userinfo, _, stored_pieces = _split_url(str(stored))
    for i, part in enumerate(userinfo):
        if part == SECRET_PLACEHOLDER and i < len(stored_userinfo):
            userinfo[i] = stored_userinfo[i]
    # A name can occur more than once: placeholders take the hidden values of that name in order.
    available: Dict[tuple[bool, str], list[str]] = {}
    for _, key, value in _hidden_parameters(stored_pieces):
        available.setdefault(key, []).append(value)
    in_query = False
    for i, piece in enumerate(pieces):
        if i % 2:
            in_query = in_query or piece in "?#"
            continue
        name = "" if piece == SECRET_PLACEHOLDER else piece.partition("=")[0]
        if piece in (SECRET_PLACEHOLDER, f"{name}={SECRET_PLACEHOLDER}") and available.get((in_query, name)):
            value = available[(in_query, name)].pop(0)
            pieces[i] = f"{name}={value}" if name else value
    restored = _join_url(scheme, userinfo, host, pieces)
    if SECRET_PLACEHOLDER in restored:
        raise missing
    return restored


def _env_names(value: Any) -> list[str]:
    """Names of all ${VAR} references in a value."""
    return re.findall(r"\$\{(\w+)\}", value) if isinstance(value, str) else []


def _foreign_names(value: Any) -> list[str]:
    """Referenced variables that are not meant for MQTT."""
    return [name for name in _env_names(value) if not name.startswith("MQTT_")]


def missing_variables(value: Any) -> list[str]:
    """Referenced variables that are not set, or empty: Compose passes an unset variable as an empty one."""
    return [name for name in _env_names(value) if not os.environ.get(name)]


def login_notes(mqtt: Dict[str, Any]) -> list[str]:
    """What is wrong with the references in the MQTT login, for the log and the MQTT page. Without any value."""
    notes = []
    for field in CREDENTIALS:
        foreign, missing = _foreign_names(mqtt.get(field)), missing_variables(mqtt.get(field))
        if foreign:
            note = (
                f"The MQTT {field} uses the variable {', '.join(foreign)}, which is not resolved: only variables "
                "whose names start with MQTT_ can be used. Rename it in the container environment and in config.yaml "
                "on the host."
            )
        elif missing:
            note = f"The MQTT {field} uses the variable {', '.join(missing)}, which is not set or empty."
        else:
            continue
        override = f"MQTT_{field.upper()}"
        if os.environ.get(override) and override not in missing:
            note += f" The variable {override} is used instead."
        notes.append(note)
    return notes


def check_credentials(mqtt: Dict[str, Any]) -> None:
    """Raise if the MQTT username or password is a list or similar, or references a variable not meant for MQTT."""
    for field in CREDENTIALS:
        value = mqtt.get(field)
        if isinstance(value, (dict, list, set, tuple, bytes)):  # could hide a reference; the client needs text
            raise SecretError(f"The MQTT {field} must be text.")
        foreign = _foreign_names(value)
        if foreign:
            raise SecretError(
                f"The MQTT username and password can only use variables whose names start with MQTT_, not {foreign[0]}. "
                "Rename the variable in the container environment and in config.yaml on the host."
            )


def new_reference(mqtt: Dict[str, Any], stored: Dict[str, Any]) -> Optional[str]:
    """The credential field with a ${VAR} reference that is not stored exactly like this in the same field, or None."""
    return next((f for f in CREDENTIALS if _env_names(mqtt.get(f)) and mqtt[f] != stored.get(f)), None)


def service_mqtt(config: Any) -> Dict[str, Any]:
    """The mqtt section as the service will read it from the file.

    Raises:
        SecretError: the written config could not be read again.
    """
    return dict(_section(_as_service(config), "mqtt"))


def _as_service(config: Any) -> Dict[str, Any]:
    """The config as the service will read it from the file, before any check.

    The service uses PyYAML. It resolves some values differently than ruamel, for example the port 03533.
    """
    text = dump_config_string(config)
    _reload(text)
    try:
        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:  # the messages can quote values
        raise SecretError(
            "The config contains a value or tag that cannot be read by the service, so it is not saved."
        ) from None


def has_broker(mqtt: Any) -> bool:
    return broker_address(mqtt)[0] not in NO_BROKER


def broker_lock(mqtt: Dict[str, Any]) -> list[str]:
    """Where the credentials of an mqtt section come from the environment. If anywhere, a saved broker must stay.

    ["MQTT_PASSWORD"] if that variable is set, because it overrides every configured password. Otherwise the fields
    that contain a ${VAR} reference.
    """
    if os.environ.get("MQTT_PASSWORD"):  # same test as in mqtt_publisher.py
        return ["MQTT_PASSWORD"]
    return [field for field in CREDENTIALS if _env_names(mqtt.get(field))]


def _check_mqtt(submitted: Any, stored: Any) -> None:
    """Raise if a value from the environment could reach another broker than the saved one."""
    mqtt = service_mqtt(submitted)
    check_credentials(mqtt)
    try:
        saved = None if stored is None else service_mqtt(stored)
    except SecretError:
        saved = None
    if saved is not None and not has_broker(saved):
        return  # first setup

    host = "in config.yaml on the host and restart the container."
    lock = broker_lock(mqtt)
    # An unreadable config can have a broker, so any broker counts as another one
    if lock and (saved is None or broker_address(mqtt) != broker_address(saved)):
        source = "the variable MQTT_PASSWORD" if lock == ["MQTT_PASSWORD"] else "an environment variable"
        problem = "the saved config cannot be read" if saved is None else "broker and port are locked"
        raise SecretError(f"The MQTT login uses {source}, and {problem}. Change the broker {host}")
    if not has_broker(mqtt):  # the next save would count as the first setup
        raise SecretError(f"A saved MQTT broker cannot be removed here. Remove it {host}")
    field = new_reference(mqtt, saved or {})
    if field:
        raise SecretError(
            f"The MQTT {field} can keep a saved ${{VAR}} reference, but a new or changed one is not accepted here. "
            f"Add it {host}"
        )


def removed_broker_hint(stored: Any) -> Optional[str]:
    """What to do instead of saving a config without the mqtt section, or None if no broker is saved."""
    try:
        _check_mqtt({}, stored)
    except SecretError as e:
        return str(e)
    return None


def broker_address(mqtt: Any) -> tuple:
    """Comparable (host, port) of an mqtt section, to decide whether a stored password may be used."""
    mqtt = mqtt if isinstance(mqtt, dict) else {}
    port = mqtt.get("port", 1883)
    try:
        port = int(port)
    except (TypeError, ValueError):
        pass
    return str(mqtt.get("broker") or "").strip().lower(), port


def _section(config: Any, name: str) -> Dict[str, Any]:
    section = config.get(name) if isinstance(config, dict) else None
    return section if isinstance(section, dict) else {}


def _nodes(root: Any) -> Iterator[Any]:
    """Every mapping and list below ``root`` once, also if aliases share them."""
    seen, todo = set(), [root]
    while todo:
        node = todo.pop()
        if isinstance(node, (dict, list, tuple)) and id(node) not in seen:
            seen.add(id(node))
            yield node
            todo.extend(node.values() if isinstance(node, dict) else node)


def _compose(text: str) -> Any:
    """Node tree of a YAML text. An anchor has one node, so an alias shows as a node that is used more than once."""
    try:
        return yaml.compose(text)
    except yaml.YAMLError:  # the message quotes lines of the config
        raise SecretError("The config uses YAML anchors in a way that cannot be checked, remove them.") from None


def _yaml_uses(root: Any) -> tuple[Dict[int, int], Dict[int, Any]]:
    """How often each node of a composed document is used, and the nodes, both by id."""
    uses, nodes, todo = {id(root): 1}, {id(root): root}, [root]
    while todo:
        node = todo.pop()
        children = [] if isinstance(node, yaml.ScalarNode) else node.value
        for child in [c for pair in children for c in pair] if isinstance(node, yaml.MappingNode) else children:
            uses[id(child)] = uses.get(id(child), 0) + 1
            if id(child) not in nodes:
                nodes[id(child)] = child
                todo.append(child)
    return uses, nodes


def _yaml_values(node: Any, key: str) -> Iterator[tuple[Any, bool]]:
    """All values that a composed mapping has for a key, and if a merge key (<<) supplies them."""
    seen, todo = set(), [(node, False)]
    while todo:
        node, merged = todo.pop()
        if isinstance(node, yaml.SequenceNode) and merged:
            todo.extend((source, True) for source in node.value)
        if not isinstance(node, yaml.MappingNode) or id(node) in seen:
            continue
        seen.add(id(node))
        yield from ((value, merged) for name, value in node.value if name.value == key)
        todo.extend((value, True) for name, value in node.value if name.value == "<<")


def _is_secret(value: Any, kind: str) -> bool:
    return _is_hidden(value) and (kind == "value" or redact_url(value) != str(value))


def refuse_unclear_secrets(config: Any) -> None:
    """Raise if an alias or merge key supplies or reaches the value at a secret path.

    Such a value is readable in a second place. The path decides, not the value: a placeholder or a camera URL without
    credentials does not look like a secret, but can stand for one or become one.

    The service still runs with such a file. It only cannot be shown or saved in the web UI.
    """
    if not isinstance(config, dict):
        return
    root = _compose(dump_config_string(config))
    uses, _ = _yaml_uses(root)
    for section_name, key in SECRET_PATHS:
        unclear = False
        for section, section_merged in _yaml_values(root, section_name):
            for node, merged in _yaml_values(section, key):
                unclear |= section_merged or merged or max(uses[id(n)] for n in (root, section, node)) > 1
        # The same object in two places: PyYAML (the running config) copies merged keys, and ruamel writes aliased
        # binary values out, so neither is an alias in the dump. Python itself reuses None, short text, booleans and
        # small numbers, so those say nothing.
        value = _section(config, section_name).get(key)
        reused = (
            value is None
            or isinstance(value, int) and -5 <= value <= 256  # also booleans
            or isinstance(value, str) and len(value) < 2
        )
        if not reused:
            unclear |= sum(v is value for n in _nodes(config) for v in (n.values() if isinstance(n, dict) else n)) > 1
        if unclear:
            raise SecretError(
                f"{section_name}.{key} is a secret, but a YAML alias (*name) or merge key (<<) supplies it or uses it "
                f"in another place, where it would be readable. In config.yaml, write the {section_name} section out "
                "without them. Until then the config cannot be shown or saved here."
            )


def _verify_redacted(original: str, redacted: str) -> None:
    """Raise if a secret of the original text is still in the redacted one. Does not rely on how it was redacted."""
    loader = yaml.SafeLoader(original)
    try:
        root = loader.get_single_node()
        secrets = []
        for path, kind in SECRET_PATHS.items():
            node = root
            for key in path:  # PyYAML itself resolves merge keys here, as it does for the service
                if isinstance(node, yaml.MappingNode):
                    loader.flatten_mapping(node)
                    node = next((value for name, value in reversed(node.value) if name.value == key), None)
                else:
                    node = None
            if isinstance(node, yaml.ScalarNode) and not node.tag.endswith(":null") and _is_secret(node.value, kind):
                secrets.append(node.value)
    except yaml.YAMLError:
        raise SecretError("The config cannot be checked for secrets, so it is not shown.") from None
    finally:
        loader.dispose()

    def count(text: str, secret: str) -> tuple[int, int]:
        """Scalars that hold the secret: all, and those that an alias or merge key can bring to another place."""
        root = _compose(text)
        uses, nodes = _yaml_uses(root)
        risky = [node for i, node in nodes.items() if uses[i] > 1]
        for node in nodes.values():
            if isinstance(node, yaml.MappingNode):
                risky += [value for name, value in node.value if name.value == "<<"]
        reached = {i for node in risky for i in _yaml_uses(node)[1]}
        found = [i for i, node in nodes.items() if isinstance(node, yaml.ScalarNode) and node.value == secret]
        return len(found), len(reached.intersection(found))

    for secret in secrets:
        # An equal value elsewhere, such as a user name, may stay. The secret itself must be gone.
        left, reachable = count(redacted, secret)
        if reachable or left >= count(original, secret)[0]:
            raise SecretError("A stored secret could not be hidden, so the config is not shown.")


def _reload(text: str) -> CommentedMap:
    try:
        return load_config_string(text)
    except Exception:  # ruamel cannot read back every merge key it writes, and its messages can quote values
        raise SecretError("The config uses YAML merge keys (<<) that cannot be written back, remove them.") from None


def redact_text(config: Any) -> str:
    """YAML text of the config with every stored secret replaced by the placeholder (comments kept).

    Raises:
        SecretError: a secret cannot be hidden safely.
    """
    refuse_unclear_secrets(config)
    original = dump_config_string(config)
    copied = _reload(original)
    for (section_name, key), kind in SECRET_PATHS.items():
        section = _section(copied, section_name)
        value = section.get(key)
        if _is_secret(value, kind):
            hidden = SECRET_PLACEHOLDER if kind == "value" else redact_url(value)
            quoted = isinstance(value, (DoubleQuotedScalarString, SingleQuotedScalarString))
            section[key] = type(value)(hidden) if quoted else hidden
    text = dump_config_string(copied)
    _verify_redacted(original, text)
    return text


def redact(config: Any) -> Any:
    """Like redact_text, as a config."""
    return _reload(redact_text(config)) if isinstance(config, dict) else copy.deepcopy(config)


def _strings(root: Any) -> Iterator[str]:
    for node in _nodes(root):
        yield from (v for v in (node.values() if isinstance(node, dict) else node) if isinstance(v, str))


def _put_back(section: Dict[str, Any], stored_section: Dict[str, Any], key: str, value: Any) -> None:
    """Set a restored value. An unchanged comment behind it returns to its column, which the placeholder shifted."""
    section[key] = value
    if isinstance(section, CommentedMap) and isinstance(stored_section, CommentedMap):
        old, new = stored_section.ca.items.get(key), section.ca.items.get(key)
        if old and new and old[2] and new[2] and old[2].value == new[2].value:
            section.ca.items[key] = old


def restore(submitted: Any, stored: Any) -> Any:
    """Put the stored secrets back where a submitted config has the placeholder. Changes and returns ``submitted``.

    Raises:
        SecretError: a placeholder has no stored counterpart, the secret was saved for another server, or an
            alias or merge key uses it.
    """
    refuse_unclear_secrets(submitted)  # first, because it explains more than an error about a placeholder

    mqtt = _section(submitted, "mqtt")
    if mqtt.get("password") == SECRET_PLACEHOLDER:
        stored_mqtt = _section(stored, "mqtt")
        password = stored_mqtt.get("password")
        if password is None or password == "":
            raise PasswordRequired(
                f"mqtt.password contains the placeholder {SECRET_PLACEHOLDER}, but no password is stored. "
                "Enter the password or remove the line."
            )
        if broker_address(service_mqtt(submitted)) != broker_address(service_mqtt(stored)):
            raise PasswordRequired(
                "The stored MQTT password is only used for the saved broker. "
                "Enter the password again to use another broker address or port."
            )
        _put_back(mqtt, stored_mqtt, "password", password)

    images = _section(submitted, "images")
    stored_images = _section(stored, "images")
    src = images.get("src")
    if isinstance(src, str) and SECRET_PLACEHOLDER in src:
        _put_back(images, stored_images, "src", restore_url(src, stored_images.get("src")))

    if any(SECRET_PLACEHOLDER in value for value in _strings(submitted)):
        raise SecretError(f"The placeholder {SECRET_PLACEHOLDER} cannot be saved as a value. Enter the real value.")
    refuse_unclear_secrets(submitted)  # what is written is what has to be safe
    return submitted


def prepare_save(submitted: Any, stored: Any) -> Any:
    """Restore the stored secrets and check everything that must hold before a submitted config is written.

    Args:
        submitted: Config with placeholders. It is changed.
        stored: Saved config, or None if there is one that cannot be read.

    Raises:
        SecretError: the config must not be saved. The message is meant for the user.
    """
    refuse_unclear_secrets(submitted)
    _check_mqtt(submitted, stored)  # before restore(), which would ask for the password of a locked broker
    config = restore(submitted, stored)
    _check_mqtt(config, stored)
    return config


# scheme://host[:port], also accepted with the slash that a copied address ends with
ORIGIN_PATTERN = r"^https?://[A-Za-z0-9_.-]+(:[0-9]{1,5})?/?$"

# JSON Schema for config validation
CONFIG_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Water Meter AI Service Configuration",
    "type": "object",
    "required": ["images", "mqtt", "inference"],
    "properties": {
        "images": {
            "type": "object",
            "description": "Image source configuration",
            "required": ["digits", "arrows"],
            "properties": {
                "process_separate": {
                    "type": "boolean",
                    "description": "Fetch individual images (true) or extract ROIs from whole image (false)",
                },
                "src": {"type": "string", "description": "URL of the whole meter image"},
                "timeout": {
                    "type": "number",
                    "description": "Seconds without any data from the camera before a fetch fails (default 30)",
                },
                "max_fetch_seconds": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Give up a reading when its images are not complete after this time (default 120)",
                },
                "fetch_delay": {
                    "type": "number",
                    "description": "Delay between individual image fetches when process_separate is true (default 0.1)",
                },
                "digits": {"type": "array", "description": "List of digit image IDs", "items": {"type": "string"}},
                "arrows": {
                    "type": "array",
                    "description": "List of arrow/analog image IDs",
                    "items": {"type": "string"},
                },
            },
        },
        "detection": {
            "type": "object",
            "description": "ROI detection settings for whole image mode",
            "properties": {
                "rotation": {"type": "number", "description": "Image rotation in degrees"},
                "fisheye_correction": {"type": "number", "description": "Lens distortion correction coefficient k1 (-1.0 to +1.0)"},
                "tilt_x": {
                    "type": "number",
                    "minimum": -30,
                    "maximum": 30,
                    "description": "Tilt around the horizontal axis in degrees, for a camera that looks from the side",
                },
                "tilt_y": {
                    "type": "number",
                    "minimum": -30,
                    "maximum": 30,
                    "description": "Tilt around the vertical axis in degrees, for a camera that looks from the side",
                },
                "regions_to_check": {
                    "type": "array",
                    "description": "Regions that may not fit since the correction changed. Set and removed by the app",
                    "items": {"type": "string", "enum": ["markers", "digits", "analogs"]},
                },
                "digits": {
                    "type": "object",
                    "properties": {
                        "count": {"type": "integer", "description": "Number of digit positions"},
                        "rois": {
                            "type": "array",
                            "description": "ROI coordinates (normalized 0-1)",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "x": {"type": "number", "minimum": 0, "maximum": 1},
                                    "y": {"type": "number", "minimum": 0, "maximum": 1},
                                    "width": {"type": "number", "minimum": 0, "maximum": 1},
                                    "height": {"type": "number", "minimum": 0, "maximum": 1},
                                },
                            },
                        },
                    },
                },
                "analogs": {
                    "type": "object",
                    "properties": {
                        "count": {"type": "integer", "description": "Number of analog positions"},
                        "rois": {
                            "type": "array",
                            "description": "ROI coordinates (normalized 0-1)",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "x": {"type": "number", "minimum": 0, "maximum": 1},
                                    "y": {"type": "number", "minimum": 0, "maximum": 1},
                                    "width": {"type": "number", "minimum": 0, "maximum": 1},
                                    "height": {"type": "number", "minimum": 0, "maximum": 1},
                                },
                            },
                        },
                    },
                },
                "markers": {
                    "type": "array",
                    "description": "Alignment marker positions",
                    "items": {
                        "type": "object",
                        "properties": {
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "width": {"type": "number"},
                            "height": {"type": "number"},
                        },
                    },
                },
            },
        },
        "trigger": {
            "type": "object",
            "description": "Trigger mode configuration",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["mqtt", "cyclic", "both"],
                    "description": "Trigger mode: mqtt (external triggers), cyclic (periodic polling), or both",
                },
                "cyclic_interval": {
                    "type": "integer",
                    "minimum": 10,
                    "description": "Seconds between readings in cyclic/both mode",
                },
            },
        },
        "mqtt": {
            "type": "object",
            "description": "MQTT broker settings",
            "required": ["broker", "port"],
            "properties": {
                "broker": {"type": "string", "description": "MQTT broker hostname/IP"},
                "port": {"type": "integer", "description": "MQTT broker port"},
                "client_id": {"type": "string", "description": "MQTT client identifier"},
                "keepalive": {"type": "integer", "description": "Keepalive interval in seconds"},
                "trigger_topic": {"type": "string", "description": "Topic to listen for triggers"},
                "trigger_payload": {"type": "string", "description": "Payload that triggers processing"},
                "reset_topic": {"type": "string", "description": "Topic for reset commands"},
                "username": {
                    "type": "string",
                    "description": "MQTT broker username (optional, env MQTT_USERNAME overrides)",
                },
                "password": {
                    "type": "string",
                    "description": "MQTT broker password (optional, env MQTT_PASSWORD overrides)",
                },
            },
        },
        "homeassistant": {
            "type": "object",
            "description": "Home Assistant integration",
            "properties": {
                "enabled": {"type": "boolean", "description": "Enable HA integration"},
                "discovery_prefix": {"type": "string", "description": "HA MQTT discovery prefix"},
                "publish_topic": {"type": "string", "description": "Topic to publish readings"},
                "device_id": {
                    "type": "string",
                    "pattern": "^[a-zA-Z0-9_-]+$",
                    "description": (
                        "Identity of this instance in Home Assistant. A second instance on the same broker needs its "
                        "own device_id, publish_topic and mqtt.client_id. Changing it creates new entities"
                    ),
                    "default": "watermeter_ai",
                },
                "device": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "manufacturer": {"type": "string"},
                        "model": {"type": "string"},
                    },
                },
            },
        },
        "health": {
            "type": "object",
            "description": "When the reading is reported as a problem (dashboard banner, Home Assistant problem sensor)",
            "properties": {
                "max_reading_age_minutes": {
                    "type": "number",
                    "minimum": 1,
                    "description": (
                        "Problem when the last accepted reading is older. Default: three reading intervals but at "
                        "least 30 minutes; 12 hours when trigger.mode is mqtt"
                    ),
                },
                "max_consecutive_rejections": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Problem after this many rejected readings in a row",
                    "default": 10,
                },
            },
        },
        "inference": {
            "type": "object",
            "description": "Model inference settings",
            "required": ["confidence_threshold"],
            "properties": {
                "confidence_threshold": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Minimum confidence for valid predictions",
                },
                "device": {
                    "type": "string",
                    "enum": ["CPU", "GPU", "AUTO"],
                    "description": "OpenVINO inference device",
                },
                "digits_model": {"type": "string", "description": "Path to digits model"},
                "digits_classes": {"type": "array", "items": {"type": "string"}, "description": "Digit class labels"},
                "digits_resolution": {"type": "integer", "description": "Input resolution for digits"},
                "arrows_model": {"type": "string", "description": "Path to arrows model"},
                "arrows_classes": {"type": "array", "items": {"type": "string"}, "description": "Arrow class labels"},
                "arrows_resolution": {"type": "integer", "description": "Input resolution for arrows"},
                "arrows_mode": {
                    "type": "string",
                    "enum": ["model", "opencv", "calibrated"],
                    "description": (
                        "Arrow inference backend: 'model' (ML/OpenVINO), 'opencv' (color threshold around the crop "
                        "centre) or 'calibrated' (needle tip around the calibrated pivot, interpolated between the "
                        "scale ticks; needs POST /api/arrows/calibrate, falls back to 'opencv' per dial without it)"
                    ),
                    "default": "model",
                },
                "calibrated_arrows": {
                    "type": "object",
                    "description": "Settings for arrows_mode='calibrated' (colour thresholds come from opencv_arrows)",
                    "properties": {
                        "calibration_file": {
                            "type": "string",
                            "description": "Calibration JSON written by POST /api/arrows/calibrate (must be inside /data)",
                            "default": "/data/arrow_calibration.json",
                        },
                        "tip_percentile": {
                            "type": "number",
                            "minimum": 50,
                            "maximum": 99.5,
                            "description": "Needle pixels beyond this distance percentile count as the tip",
                            "default": 95,
                        },
                    },
                    "additionalProperties": False,
                },
                "opencv_arrows": {
                    "type": "object",
                    "description": "Settings for OpenCV-based arrow detection (used when arrows_mode='opencv')",
                    "properties": {
                        "hue_ranges": {
                            "type": "array",
                            "description": "HSV hue ranges for arrow color detection (OpenCV 0-179 scale)",
                            "items": {
                                "type": "array",
                                "items": {"type": "integer"},
                                "minItems": 2,
                                "maxItems": 2,
                            },
                            "default": [[0, 15], [165, 180]],
                        },
                        "saturation_min": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 255,
                            "description": "Minimum HSV saturation for arrow pixels",
                            "default": 50,
                        },
                        "value_min": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 255,
                            "description": "Minimum HSV value (brightness) for arrow pixels. "
                            "Without it, the limit follows the brightness of the needle: 50, or less in a dark picture",
                        },
                    },
                    "additionalProperties": False,
                },
                "data_collection": {
                    "type": "object",
                    "description": "Collects images of all readings for training. Read at the start",
                    "properties": {
                        "enabled": {"type": "boolean", "default": False},
                        "quota_per_class": {"description": "No longer used"},
                        "dedup_enabled": {"type": "boolean", "default": True},
                        "dedup_threshold": {"description": "No longer used"},
                    },
                    "additionalProperties": False,
                },
            },
        },
        "plausibility": {
            "type": "object",
            "description": "Reading plausibility checks",
            "properties": {
                "enable_reverse_detection": {"type": "boolean", "description": "Reject readings that go backwards"},
                "enable_rate_limit": {"type": "boolean", "description": "Limit the flow, and let doubtful steps wait for three agreeing readings"},
                "max_rate_per_hour": {"type": "number", "description": "Maximum m³/hour; a faster step counts only when three readings in a row agree"},
                "max_rate_per_reading": {"type": "number", "description": "Maximum change per reading"},
                "rate_history_size": {"type": "integer", "description": "Number of readings for rate averaging"},
                "reverse_tolerance": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Decreases up to this many m³ are treated as jitter (held, not rejected)",
                },
                "reanchor_after": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Re-anchor baseline after this many consistent lower readings, or higher readings after downtime (0 = off)",
                },
                "reanchor_max_spread": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Max spread (m³) of the lower readings that may trigger re-anchoring",
                },
                "enable_consistency_check": {
                    "type": "boolean",
                    "description": "Check half/upper consistency between positions",
                },
                "enable_leak_detection": {
                    "type": "boolean",
                    "description": "Detect sustained high consumption (leak warning)",
                    "default": True,
                },
                "sustained_rate_threshold": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Rate threshold in m³/h for leak detection (each interval must exceed this)",
                },
                "sustained_rate_readings": {
                    "type": "integer",
                    "minimum": 2,
                    "description": "Number of consecutive above-threshold intervals before warning fires",
                },
            },
        },
        "correction": {
            "type": "object",
            "description": "Correction of an unsure dial that contradicts the dial before it",
            "properties": {
                "enabled": {
                    "type": "boolean",
                    "description": "Correct dials of a dial model with 50 or 100 classes. Without effect for all others and for digits",
                    "default": False,
                },
                "confidence_threshold": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Only correct dials with confidence below this threshold",
                },
                "min_signal_agreement": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 4,
                    "description": "Not used any more",
                },
                "min_alternative_confidence": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Minimum softmax probability for an alternative to be considered",
                },
                "rate_tolerance_factor": {
                    "type": "number",
                    "minimum": 1.0,
                    "description": "Not used any more",
                },
                "max_corrections_per_reading": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 7,
                    "description": "Maximum number of dials to correct per reading",
                },
                "top_k": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": 10,
                    "description": "Number of softmax alternatives to retrieve from model",
                },
                "cross_arrow_confidence_gate": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Minimum confidence of the dial before, which the correction relies on",
                },
            },
        },
        "confirmation": {
            "type": "object",
            "description": "User confirmation via Home Assistant for uncertain readings (BL-07)",
            "properties": {
                "enabled": {
                    "type": "boolean",
                    "description": "Enable user confirmation flow for uncertain readings",
                    "default": False,
                },
                "request_topic": {"type": "string", "description": "MQTT topic to publish confirmation requests"},
                "response_topic": {"type": "string", "description": "MQTT topic to subscribe for user responses"},
                "timeout_minutes": {
                    "type": "number",
                    "minimum": 1,
                    "maximum": 60,
                    "description": "Auto-reject pending confirmation after this many minutes",
                },
                "min_warnings": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Trigger confirmation if reading has >= N warnings, not counting low confidence",
                },
                "min_low_confidence_positions": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Trigger confirmation if >= N positions are below confidence threshold",
                },
                "max_rate_jump_factor": {
                    "type": "number",
                    "minimum": 1.0,
                    "description": "Trigger confirmation if rate exceeds factor * average rate",
                },
            },
        },
        "low_confidence": {
            "type": "object",
            "description": "Low confidence image handling",
            "properties": {
                "warn_enabled": {"type": "boolean", "description": "Show warnings for low confidence"},
                "save_enabled": {"type": "boolean", "description": "Save low confidence images for training"},
                "save_path": {"type": "string", "description": "Base path for saving images"},
                "save_rate_limit": {"type": "integer", "description": "Minimum seconds between saves per ID"},
                "dedup_enabled": {
                    "type": "boolean",
                    "description": "Leave out images that look like one of the same position and reading",
                    "default": True,
                },
                "dedup_threshold": {"description": "No longer used"},
                "dedup_scope": {
                    "type": "string",
                    "enum": ["input", "input+ground_truth"],
                    "description": "Compare against input folder only, or also against ground truth",
                    "default": "input+ground_truth",
                },
            },
        },
        "persistence": {
            "type": "object",
            "description": "State persistence settings",
            "properties": {
                "enabled": {"type": "boolean", "description": "Enable state persistence"},
                "state_file": {"type": "string", "description": "Path to state file"},
            },
        },
        "alignment": {
            "type": "object",
            "description": "Image alignment against the reference frame",
            "additionalProperties": False,
            "properties": {
                "method": {
                    "type": "string",
                    "enum": ["template", "features"],
                    "description": "template: marker matchTemplate; features: AKAZE keypoints + homography vs reference",
                },
                "min_inliers": {
                    "type": "integer",
                    "minimum": 8,
                    "description": "Feature alignment: minimum homography inlier matches",
                },
                "min_inlier_ratio": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Feature alignment: minimum inlier share of ratio-test matches",
                },
                "marker_confidence_threshold": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Template alignment: minimum matchTemplate score",
                },
                "archive_raw_images": {"type": "boolean", "description": "Archive every fetched whole image"},
                "archive_dir": {"type": "string", "description": "Raw image archive directory"},
                "archive_max_age_days": {"type": "integer", "minimum": 1, "description": "Archive retention in days"},
                "max_consecutive_failures": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Consecutive alignment failures before pipeline goes STALE",
                },
            },
        },
        "dashboard": {
            "type": "object",
            "description": "Web dashboard settings",
            "properties": {
                "host": {"type": "string", "description": "Listen address"},
                "port": {"type": "integer", "description": "Listen port"},
                "auto_refresh_interval": {
                    "type": "integer",
                    "description": "Seconds between two refreshes of Home, 2 to 60 (default 5). Other values count as 5",
                },
            },
        },
        "security": {
            "type": "object",
            "description": "Protection of the web UI",
            "properties": {
                "frame_ancestors": {
                    "type": "array",
                    "description": "Origins that may show the web UI in a frame, such as http://homeassistant.local:8123 "
                    "(default: none)",
                    "items": {"type": "string", "pattern": ORIGIN_PATTERN},
                },
            },
        },
        "logging": {
            "type": "object",
            "description": "Logging configuration",
            "properties": {
                "level": {"type": "string", "enum": ["DEBUG", "INFO", "WARNING", "ERROR"], "description": "Log level"},
                "format": {"type": "string", "description": "Log format string"},
                "file": {"type": ["string", "null"], "description": "Log file path (null for stdout)"},
            },
        },
    },
}


def get_config_schema() -> Dict[str, Any]:
    """Get the JSON schema for config validation."""
    return CONFIG_SCHEMA


def get_config_schema_json() -> str:
    """Get the JSON schema as a formatted JSON string."""
    return json.dumps(CONFIG_SCHEMA, indent=2)


# ── Data-collection defaults ──────────────────────────────────────────────

DATA_COLLECTION_DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "dedup_enabled": True,
}


def get_data_collection_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Return data_collection config with defaults applied.

    Works even when the ``data_collection`` key is absent from the
    inference section (returns all defaults).
    """
    inference = config.get("inference", {})
    user = inference.get("data_collection", {})
    return {**DATA_COLLECTION_DEFAULTS, **user}


def validate_config_schema(config: Dict[str, Any]) -> Dict[str, Any]:
    """Validate a config dict against the full JSON Schema.

    Returns:
        Dict with 'valid' (bool) and 'error' (str or None).
    """
    import jsonschema

    try:
        jsonschema.validate(instance=dict(config), schema=CONFIG_SCHEMA)
        return {"valid": True, "error": None}
    except jsonschema.ValidationError as exc:
        return {"valid": False, "error": exc.message}
