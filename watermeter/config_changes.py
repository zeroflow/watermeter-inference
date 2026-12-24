"""Saves a change of config.yaml and applies it to the running service, one change after the other (design D6)."""

import asyncio
from pathlib import Path
from typing import Any, Callable

from . import config_utils, watermeter_service

CONFIG_PATH = Path("config.yaml")

# Held until a saved config is applied, so the running config never falls behind the file.
_order = asyncio.Lock()
_running: set[asyncio.Task] = set()


def _save_and_load(change: Callable[[Path], Any]) -> tuple[Any, dict]:
    with config_utils.config_lock:
        return change(CONFIG_PATH), config_utils.load_runtime_config(CONFIG_PATH)


async def change_config(change: Callable[[Path], Any], apply: Callable[[dict], Any]) -> tuple[Any, Any]:
    """Save with ``change`` and hand the new runtime config to ``apply``.

    Args:
        change: Gets the path and saves with config_utils. Runs in a worker thread, with the config lock held.
        apply: Gets the config with resolved references. Runs on the event loop.

    Returns:
        The results of both. If ``change`` raises, nothing is applied.
    """

    async def run() -> tuple[Any, Any]:
        async with _order:
            result, config = await asyncio.to_thread(_save_and_load, change)
            return result, apply(config)

    # Not cancelled with the request: a config that is written but not applied would differ from the running one
    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)
    return await asyncio.shield(task)


def replace_running_config(config: dict) -> None:
    """Enough for settings that are read from the config at each reading, such as the regions."""
    watermeter_service.get_service().config = config


async def update_running_config(
    updater: Callable[[Any], None], apply: Callable[[dict], Any] = replace_running_config
) -> None:
    """update_config() for the running service, without a reload unless ``apply`` does one."""
    await change_config(lambda path: config_utils.update_config(path, updater), apply)
