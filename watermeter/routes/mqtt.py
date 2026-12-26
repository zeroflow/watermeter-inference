"""MQTT configuration routes: get/save MQTT config and test broker connection."""

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import config_utils, mqtt_login, watermeter_service
from ..config_changes import CONFIG_PATH, change_config
from ..url_guard import UrlRefused, check_host

logger = logging.getLogger(__name__)

router = APIRouter()

BROKER_LOOKUP_TIMEOUT = 5  # seconds

# Importable reference to the MQTT client class — allows monkeypatching in tests.
# paho.mqtt.client is mocked in the unit test conftest, so we import it lazily
# via this module-level variable instead of at function call time.
try:
    import paho.mqtt.client as _mqtt_module

    mqtt_client_class = _mqtt_module.Client
    _mqtt_callback_api = _mqtt_module.CallbackAPIVersion.VERSION2
except Exception:  # paho not available (e.g. unit-test environment)
    mqtt_client_class = None  # type: ignore[assignment]
    _mqtt_callback_api = None


def _stored_mqtt() -> dict:
    """The mqtt section of config.yaml, or an empty dict if there is none."""
    if not CONFIG_PATH.exists():
        return {}
    return config_utils.service_mqtt(config_utils.load_config(CONFIG_PATH))


@router.get(
    "/api/mqtt/config",
    tags=["MQTT"],
    summary="Get MQTT configuration",
    description=(
        "Returns MQTT, trigger and Home Assistant config. "
        "${...} tokens stay visible, a stored password is replaced by a placeholder. "
        "connection tells whether the service is connected, and why not"
    ),
)
async def get_mqtt_config():
    """Return mqtt/trigger/homeassistant sections from config.yaml (tokens not resolved, secrets redacted)."""
    try:
        if not CONFIG_PATH.exists():
            return JSONResponse(
                {"success": False, "message": "Config file not found"},
                status_code=404,
            )

        # Read raw file via ruamel to preserve ${...} tokens
        stored = await asyncio.to_thread(config_utils.load_config, CONFIG_PATH)
        raw_config = config_utils.redact(stored)

        # Extract only the relevant sections; default to empty dict if absent
        result = {
            "mqtt": dict(raw_config.get("mqtt") or {}),
            "trigger": dict(raw_config.get("trigger") or {}),
            "homeassistant": dict(raw_config.get("homeassistant") or {}),
        }
        # Lets the form say "password set" without knowing the placeholder
        result["password_stored"] = result["mqtt"].get("password") == config_utils.SECRET_PLACEHOLDER
        # Why the form must not offer another broker: MQTT_PASSWORD, or the fields with a reference
        stored_mqtt = config_utils.service_mqtt(stored)
        result["broker_lock"] = config_utils.broker_lock(stored_mqtt) if config_utils.has_broker(stored_mqtt) else []
        result["login_notes"] = config_utils.login_notes(stored_mqtt)
        result["connection"] = watermeter_service.get_service().mqtt_connection()
        return JSONResponse(result)

    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error reading MQTT config: {reason}")
        return JSONResponse(
            {"success": False, "message": f"Error: {reason}"},
            status_code=500,
        )


@router.post(
    "/api/mqtt/config",
    tags=["MQTT"],
    summary="Save MQTT configuration",
    description=(
        "Merges mqtt/trigger/homeassistant sections into config.yaml and reloads the service. "
        "Without mqtt.password the stored one is kept; mqtt.clear_password=true removes it."
    ),
)
async def save_mqtt_config(request: Request):
    """Save MQTT/trigger/HA config sections and reload service."""
    try:
        data = await request.json()

        if not CONFIG_PATH.exists():
            return JSONResponse(
                {"success": False, "message": "Config file not found"},
                status_code=404,
            )

        def _build(config):
            """Merge the submitted sections into the stored config (comments are preserved)."""
            stored = config_utils.load_config(CONFIG_PATH)  # still the same file: the lock is held
            config_utils.fill_empty_sections(config)
            for section in ("mqtt", "trigger", "homeassistant"):
                if section in data:
                    if section not in config:
                        config[section] = {}
                    for key, value in data[section].items():
                        if section == "mqtt" and key in ("password", "clear_password"):
                            continue
                        config[section][key] = value

            config_utils.refuse_unclear_secrets(stored)  # an alias would keep the old password elsewhere
            # Password: absent means keep, the clear flag removes it, anything else replaces it
            if "mqtt" in data:
                password = data["mqtt"].get("password")
                if data["mqtt"].get("clear_password") is True:
                    if "password" in config["mqtt"]:
                        config["mqtt"]["password"] = ""  # deleting the key would drop the comments that follow it
                elif password is not None:
                    config["mqtt"]["password"] = password
                else:
                    # Go through restore(), so a kept password is not sent to another broker
                    config = config_utils.redact(config)
            return config_utils.prepare_save(config, stored)

        service = watermeter_service.get_service()
        try:
            _, reload_result = await change_config(
                lambda path: config_utils.rewrite_config(path, _build), service.reload_config
            )
        except config_utils.SecretError as e:
            answer = {"success": False, "message": str(e)}
            if isinstance(e, config_utils.PasswordRequired):
                answer["password_required"] = True
            return JSONResponse(answer, status_code=400)

        message = "MQTT config saved and applied"
        if reload_result.get("mqtt_reconnected"):
            message += " (MQTT reconnected)"

        return JSONResponse({"success": True, "message": message})

    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error saving MQTT config: {reason}")
        return JSONResponse(
            {"success": False, "message": f"Error: {reason}"},
            status_code=500,
        )


@router.post(
    "/api/mqtt/test",
    tags=["MQTT"],
    summary="Test MQTT broker connection",
    description=(
        "Logs in at the broker with a temporary MQTT client, without affecting the running service. "
        "Successful only if the broker accepts the login"
    ),
)
async def test_mqtt_connection(request: Request):
    """Test MQTT broker connection with a temporary client."""
    try:
        data = await request.json()

        broker = data.get("broker", "").strip()
        if not broker:
            return JSONResponse(
                {"success": False, "message": "Broker address is required"},
                status_code=400,
            )

        port = int(data.get("port", 1883))
        if not (1 <= port <= 65535):
            return JSONResponse(
                {"success": False, "message": "Port must be between 1 and 65535"},
                status_code=400,
            )
        raw_username = data.get("username", "")
        raw_password = data.get("password")

        # The stored password goes to its own broker only
        stored = await asyncio.to_thread(_stored_mqtt)
        is_saved_broker = config_utils.broker_address({"broker": broker, "port": port}) == config_utils.broker_address(
            stored
        )
        stored_password = stored.get("password")
        if stored_password not in (None, "") and raw_password in (None, config_utils.SECRET_PLACEHOLDER):
            if not is_saved_broker:
                return JSONResponse(
                    {
                        "success": False,
                        "message": (
                            "The stored password is only used for the saved broker. "
                            "Enter the password to test another address."
                        ),
                        "password_required": True,
                    },
                    status_code=400,
                )
            raw_password = str(stored_password)
        elif raw_password == config_utils.SECRET_PLACEHOLDER:
            return JSONResponse(
                {"success": False, "message": "No password is stored. Enter the password.", "password_required": True},
                status_code=400,
            )

        credentials = {"username": raw_username, "password": raw_password}
        try:
            config_utils.check_credentials(credentials)
        except config_utils.SecretError as e:
            return JSONResponse({"success": False, "message": str(e)}, status_code=400)

        # The value of a ${VAR} is a secret too: a reference is resolved only as saved, and only for the saved broker
        if config_utils.new_reference(credentials, stored if is_saved_broker else {}):
            message = "The test uses ${VAR} references only as they are saved, and only with the saved broker. "
            if config_utils.has_broker(stored):
                message += "Enter the value itself, or change the reference or broker in config.yaml on the host."
            else:
                message += "Save the settings first and test then, or enter the value itself."
            return JSONResponse({"success": False, "message": message}, status_code=400)

        # Resolve ${ENV_VAR} tokens in credentials
        username = config_utils.resolve_env_vars(raw_username) if raw_username else ""
        password = config_utils.resolve_env_vars(raw_password) if raw_password else ""

        # Warn about unresolved env vars
        warnings = []
        if config_utils.missing_variables(raw_username):
            warnings.append(f"Unresolved env var in username: {raw_username}")
        if config_utils.missing_variables(raw_password):  # the names only, the rest can be a part of the password
            warnings.append(f"Unresolved env var in password: {', '.join(config_utils.missing_variables(raw_password))}")

        # Create a temporary MQTT client
        client_class = mqtt_client_class
        if client_class is None:
            # Fallback for environments without paho (should not happen in prod)
            return JSONResponse(
                {"success": False, "message": "paho-mqtt not available"},
                status_code=500,
            )

        try:
            if _mqtt_callback_api is not None:
                client = client_class(
                    callback_api_version=_mqtt_callback_api,
                    client_id="watermeter-test",
                )
            else:
                client = client_class(client_id="watermeter-test")
        except TypeError:
            # Mocked client_class may not accept these kwargs
            client = client_class()

        if username:
            client.username_pw_set(username, password or None)

        try:
            addresses = [broker]  # the service itself connects to the saved one, for example on the same host
            if not is_saved_broker:
                addresses = await check_host(broker, port, BROKER_LOOKUP_TIMEOUT)
            problem = await asyncio.to_thread(mqtt_login.log_in_any, client, addresses, port)
        except UrlRefused as e:
            message = f"This broker address cannot be tested: {e}. Save it first if it is the right one."
            return JSONResponse({"success": False, "message": message}, status_code=400)
        except (OSError, ConnectionRefusedError, TimeoutError) as exc:
            message = f"Connection failed: {exc}"
            if warnings:
                message += f" | Warnings: {'; '.join(warnings)}"
            return JSONResponse({"success": False, "message": message})

        if problem:
            if warnings:
                problem += f" | Warnings: {'; '.join(warnings)}"
            return JSONResponse({"success": False, "message": problem})

        result = {"success": True, "message": "Connection successful"}
        if warnings:
            result["warnings"] = warnings
        return JSONResponse(result)

    except Exception as e:
        reason = config_utils.describe_error(e)
        logger.error(f"Error testing MQTT connection: {reason}")
        return JSONResponse(
            {"status": "error", "message": f"Error: {reason}"},
            status_code=500,
        )
