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
from typing import Any, Dict, Iterator, Optional, Union
from urllib.parse import unquote_plus, urlsplit

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, SingleQuotedScalarString

logger = logging.getLogger(__name__)

# Global YAML instance configured for comment preservation
_yaml = YAML()
_yaml.preserve_quotes = True
_yaml.indent(mapping=2, sequence=4, offset=2)
_yaml.width = 120  # Line width before wrapping


def get_yaml() -> YAML:
    """Get the configured YAML instance."""
    return _yaml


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
    path = Path(path)
    with open(path, "r", encoding="utf-8") as f:
        try:
            config = _yaml.load(f)
        except YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
            raise ValueError(f"{path.name} is not valid YAML{where}") from None
        except OSError:
            raise
        except Exception as exc:  # a tag such as !!int on other text; the message quotes the value
            raise ValueError(f"{path.name} contains a value that cannot be read ({type(exc).__name__})") from None
    if isinstance(config, dict) and "aiote" in config:
        logger.warning(
            "Config section 'aiote' is deprecated and ignored; "
            "use images.src / images.timeout / images.fetch_delay instead"
        )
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
    Save a config to a YAML file, preserving comments.

    Args:
        config: The config data (CommentedMap)
        path: Path to save to
    """
    path = Path(path)
    with open(path, "w", encoding="utf-8") as f:
        _yaml.dump(config, f)
    logger.info(f"Config saved to {path}")


def load_config_string(yaml_string: str) -> CommentedMap:
    """
    Load config from a YAML string, preserving comments.

    Args:
        yaml_string: YAML content as string

    Returns:
        CommentedMap with the config data
    """
    return _yaml.load(StringIO(yaml_string))


def dump_config_string(config: CommentedMap) -> str:
    """
    Dump config to a YAML string, preserving comments.

    Args:
        config: The config data (CommentedMap)

    Returns:
        YAML string with comments preserved
    """
    stream = StringIO()
    _yaml.dump(config, stream)
    return stream.getvalue()


def update_config(path: Union[str, Path], updater) -> "CommentedMap":
    """
    Load config, apply updater function, save, and return the updated config.

    The updater receives the CommentedMap and mutates it in-place.
    Comments and formatting are preserved.

    Args:
        path: Path to the config file
        updater: Callable that receives the config and mutates it

    Returns:
        The updated config (CommentedMap)
    """
    config = load_config(path)
    updater(config)
    save_config(config, path)
    return config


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
            return {"valid": False, "error": f"Missing required sections: {', '.join(missing)}"}

        return {"valid": True, "error": None}

    except Exception as e:
        return {"valid": False, "error": str(e)}


# ── Secrets ───────────────────────────────────────────────────────────────
# Stored secrets are write-only: redact() runs before config leaves the server, restore() before it is saved.

# Stands for a stored secret in everything the server returns. Made of characters that need no quoting in YAML or
# in a URL, and unlikely enough as a real password to be refused as a value.
SECRET_PLACEHOLDER = "__stored_secret__"

# (section, key) -> how the value is hidden: as a whole, or only the credentials inside a URL.
SECRET_PATHS = {("mqtt", "password"): "value", ("images", "src"): "url"}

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


def is_env_reference(value: Any) -> bool:
    """True for a value that is only a ${VAR} reference, which is not itself secret."""
    return isinstance(value, str) and _ENV_REFERENCE.fullmatch(value) is not None


def _is_hidden(value: Any) -> bool:
    return value is not None and value != "" and not is_env_reference(value)


def _is_well_formed(url: str) -> bool:
    """False if credentials could sit outside the user info, for example after an unescaped '/' in a password."""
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


def _copy(config: Any) -> Any:
    # deepcopy would write merged keys (<<: *name) out, including a secret that is hidden at its source
    return load_config_string(dump_config_string(config)) if isinstance(config, CommentedMap) else copy.deepcopy(config)


def _nodes(root: Any) -> Iterator[Any]:
    """Every mapping and list below ``root`` once, also if aliases share them."""
    seen, todo = set(), [root]
    while todo:
        node = todo.pop()
        if isinstance(node, (dict, list, tuple)) and id(node) not in seen:
            seen.add(id(node))
            yield node
            todo.extend(node.values() if isinstance(node, dict) else node)


def _own_items(node: Any) -> list[tuple[Any, Any]]:
    """Keys (or indexes) and values of a mapping or list, without what a merge key adds."""
    if isinstance(node, CommentedMap):
        return list(node.non_merged_items())
    return list(node.items() if isinstance(node, dict) else enumerate(node))


def _yaml_child(node: Any, key: str, seen: frozenset = frozenset()) -> Any:
    """Value node of a key in a composed mapping, also if a merge key (<<) provides it. None if there is none."""
    if not isinstance(node, yaml.MappingNode) or id(node) in seen:
        return None
    for name, value in node.value:
        if name.value == key:
            return value
    for name, value in node.value:
        if name.value == "<<":
            for source in value.value if isinstance(value, yaml.SequenceNode) else [value]:
                found = _yaml_child(source, key, seen | {id(node)})
                if found is not None:
                    return found
    return None


def _shared_secrets(config: Any) -> set[tuple[str, str]]:
    """Secret paths whose value can also be read somewhere else, through an alias or a merge key."""
    present = {}
    for path, kind in SECRET_PATHS.items():
        value = _section(config, path[0]).get(path[1])
        if _is_hidden(value) and (kind == "value" or redact_url(value) != value):
            present[path] = value
    if not present:
        return set()
    # The composed document has one node per anchor, so sharing shows as a node with several parents
    try:
        root = yaml.compose(dump_config_string(config))
    except yaml.YAMLError:  # the message quotes lines of the config
        raise SecretError("The config uses YAML anchors in a way that cannot be checked, remove them.") from None
    parents: Dict[int, list[Any]] = {id(root): []}
    todo = [root]
    while todo:
        node = todo.pop()
        if isinstance(node, yaml.MappingNode):
            children = [child for pair in node.value for child in pair]
        else:
            children = node.value if isinstance(node, yaml.SequenceNode) else []
        for child in children:
            if id(child) not in parents:
                parents[id(child)] = []
                todo.append(child)
            parents[id(child)].append(node)

    shared = set()
    for path, value in present.items():
        # The same object at two places: PyYAML (the running config) copies merged keys, and ruamel writes aliased
        # binary values out, so neither is an alias in the dump. Python reuses short text, booleans and small
        # numbers itself, so those say nothing.
        reused = isinstance(value, int) and -5 <= value <= 256 or isinstance(value, str) and len(value) < 2
        if not reused and sum(item is value for node in _nodes(config) for _, item in _own_items(node)) > 1:
            shared.add(path)
        node = _yaml_child(_yaml_child(root, path[0]), path[1])
        while node is not None:
            # Any reference to the root makes the whole document readable again below it
            if len(parents[id(node)]) > (0 if node is root else 1):
                shared.add(path)
                break
            node = parents[id(node)][0] if node is not root else None
    return shared


def refuse_shared_secrets(config: Any) -> None:
    """Raise if a secret is readable at a second place, where nothing would hide it."""
    for section, key in sorted(_shared_secrets(config)):
        raise SecretError(
            f"{section}.{key} is a secret, but a YAML alias (*name) or merge key (<<) also uses it in "
            f"another place, where it would be readable. Write the {section} section without sharing it."
        )


def redact(config: Any) -> Any:
    """Return a copy of the config with every stored secret replaced by the placeholder (comments kept).

    Raises:
        SecretError: a secret is shared in a way that cannot be hidden.
    """
    shared = _shared_secrets(config)  # before copying, which loses the anchors of some value types
    config = _copy(config)
    for path, kind in SECRET_PATHS.items():
        section = _section(config, path[0])
        value = section.get(path[1])
        if not _is_hidden(value):
            continue
        hidden = SECRET_PLACEHOLDER if kind == "value" else redact_url(value)
        if hidden == value:
            continue
        if isinstance(value, (DoubleQuotedScalarString, SingleQuotedScalarString)):
            hidden = type(value)(hidden)
        section[path[1]] = hidden
        if path not in shared:
            continue
        # A file edited by hand. Hiding every equal value is safe here, because such a config cannot be saved anyway
        for node in _nodes(config):
            for name, item in _own_items(node):
                if isinstance(node, dict) and name == value:
                    raise SecretError(f"{path[0]}.{path[1]} is also used as a key. Remove that from the config file.")
                if item == value and not isinstance(node, tuple):
                    node[name] = hidden
    # Copied again, because mappings with a merge key still hold the old values of its source
    return _copy(config) if shared else config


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
        SecretError: a placeholder has no stored counterpart, the secret was saved for another server, or it is
            shared with another part of the config.
    """
    refuse_shared_secrets(submitted)

    mqtt = _section(submitted, "mqtt")
    if mqtt.get("password") == SECRET_PLACEHOLDER:
        stored_mqtt = _section(stored, "mqtt")
        password = stored_mqtt.get("password")
        if password is None or password == "":
            raise SecretError(
                f"mqtt.password contains the placeholder {SECRET_PLACEHOLDER}, but no password is stored. "
                "Enter the password or remove the line."
            )
        if broker_address(mqtt) != broker_address(stored_mqtt):
            raise SecretError(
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
    return submitted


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
                "timeout": {"type": "number", "description": "Image fetch timeout in seconds (default 30)"},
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
                            "description": "Minimum HSV value (brightness) for arrow pixels",
                            "default": 50,
                        },
                    },
                    "additionalProperties": False,
                },
                "data_collection": {
                    "type": "object",
                    "description": "Quota-based data collection mode",
                    "properties": {
                        "enabled": {"type": "boolean", "default": False},
                        "quota_per_class": {
                            "type": "integer",
                            "minimum": 1,
                            "default": 10,
                            "description": "Max images to collect per class per ROI",
                        },
                        "dedup_enabled": {"type": "boolean", "default": True},
                        "dedup_threshold": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 64,
                            "default": 10,
                        },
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
                "enable_rate_limit": {"type": "boolean", "description": "Enable rate-based plausibility checks"},
                "max_rate_per_hour": {"type": "number", "description": "Maximum m³/hour rate"},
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
            "description": "Value correction using temporal and spatial context (BL-04)",
            "properties": {
                "enabled": {
                    "type": "boolean",
                    "description": "Enable confidence-weighted value correction",
                    "default": False,
                },
                "confidence_threshold": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "Only correct positions with confidence below this threshold",
                },
                "min_signal_agreement": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 4,
                    "description": "Minimum number of contextual signals that must agree to apply correction",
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
                    "description": "Multiplier for expected rate to define plausible window",
                },
                "max_corrections_per_reading": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 7,
                    "description": "Maximum number of positions to correct per reading",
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
                    "description": "Confidence gate for cross-arrow consistency signal",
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
                    "description": "Trigger confirmation if reading has >= N warnings",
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
                    "description": "Deduplicate images before saving using perceptual hash",
                    "default": True,
                },
                "dedup_threshold": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 64,
                    "description": "Maximum hamming distance to consider images as duplicates (0=exact, 64=all different)",
                    "default": 10,
                },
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
                "auto_refresh_interval": {"type": "integer", "description": "Auto-refresh interval in seconds"},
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
    "quota_per_class": 10,
    "dedup_enabled": True,
    "dedup_threshold": 10,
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
