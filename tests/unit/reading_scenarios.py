"""A real WatermeterService on a fake clock, for tests that follow whole readings. Only camera, inference and broker are fake.

All meter values are invented.
"""

import asyncio
import datetime as datetime_module
import json
import logging
import math
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import yaml

from watermeter import (
    confirmation,
    elapsed,
    image_watch,
    meter_state,
    mqtt_publisher,
    persistence,
    published_value,
    rate_tracker,
    watermeter_service,
)
from watermeter.image_pipeline import AlignmentResult

ROOT = Path(__file__).resolve().parents[2]
CLOCK_MODULES = (
    confirmation,
    elapsed,
    mqtt_publisher,
    persistence,
    published_value,
    rate_tracker,
    watermeter_service,
)
MONOTONIC_MODULES = (elapsed, image_watch, meter_state, watermeter_service)


class Clock(datetime_module.datetime):
    """``datetime`` whose now() moves only when a test says so, and the monotonic clock next to it."""

    current = datetime_module.datetime(2026, 1, 5, 12, 0, 0)
    monotonic = 1000.0

    @classmethod
    def now(cls, tz=None):
        return Clock.current.replace(tzinfo=tz)

    @classmethod
    def advance(cls, seconds):
        """Time passes."""
        Clock.current += datetime_module.timedelta(seconds=seconds)
        Clock.monotonic += seconds

    @classmethod
    def set_wrong(cls, seconds):
        """The clock of the host is moved, and no time passes."""
        Clock.current += datetime_module.timedelta(seconds=seconds)


def config_text(tmp_path, **sections):
    """The shipped config for 3 digits and 4 dials, with changed settings per section."""
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    roi = {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}
    config.setdefault("health", {})
    config["images"]["src"] = "http://camera.example/image.jpg"
    config["mqtt"]["broker"] = "broker.example"
    config["homeassistant"]["enabled"] = True
    config["low_confidence"].update(save_enabled=False, save_path=str(tmp_path / "training"))
    config["persistence"]["state_file"] = str(tmp_path / "state.json")
    config["detection"]["digits"] = {"count": 3, "rois": [roi] * 3}
    config["detection"]["analogs"] = {"count": 4, "rois": [roi] * 4}
    for section, values in sections.items():
        config[section].update(values)
    return yaml.safe_dump(config, allow_unicode=True)


def predictions(digits, dials, confidence=None, top_k=None):
    """Predictions by position. ``confidence`` and ``top_k`` change single positions."""
    result = {}
    classes = [(f"digit_{i + 1}", "digits", c) for i, c in enumerate(digits)]
    classes += [(f"analog_{i + 1}", "arrows", c) for i, c in enumerate(dials)]
    for position, model, value in classes:
        if value is None:  # no prediction for this position
            continue
        entry = {"id": position, "class": value, "confidence": 0.99, "model": model, "image_bytes": position.encode()}
        entry["confidence"] = (confidence or {}).get(position, 0.99)
        if position in (top_k or {}):
            entry["top_k"] = [{"class": value, "confidence": entry["confidence"]}, *top_k[position]]
        result[position] = entry
    return result


def dials(value, count=4):
    """Exact needle positions for a meter value, the 0.1 dial first."""
    return tuple(f"{math.floor(round(value * 10 ** (i + 1), 6) % 10 * 100 + 1e-6) / 100:.2f}" for i in range(count))


def digits(value, count=3):
    return tuple(str(math.floor(value + 1e-9) % 10**count).zfill(count))


def started_service(config_path, client):
    service = watermeter_service.WatermeterService(str(config_path))
    service._get_active_model_name = lambda model_type: f"{model_type}-model"
    service._mqtt._get_active_model_fn = service._get_active_model_name
    service.mqtt_client = client
    service.loop = asyncio.get_running_loop()
    return service


class Bench:
    """Runs readings and collects everything that is sent to the broker."""

    def __init__(self, config_path, client):
        self.config_path = config_path
        self.client = client
        self.picture = 0
        self.service = started_service(config_path, client)

    def restart(self):
        """Go on with a new service that knows only what is on disk."""
        self.service._cancel_confirmation_timer()
        self.service = started_service(self.config_path, self.client)

    def sent(self):
        """All state messages, the oldest first."""
        topic = self.service.config["homeassistant"]["publish_topic"]
        return [json.loads(call.args[1]) for call in self.client.publish.call_args_list if call.args[0] == topic]

    async def settle(self):
        for _ in range(10):
            await asyncio.sleep(0)

    async def start(self, value):
        """Begin with this value, entered by hand: for tests about what follows, not about the first value."""
        await self.service.set_manual_value(value)
        await self.settle()

    async def read(self, digits=("0", "1", "2"), dials=("3.0", "0.0", "0.0", "0.0"), after=300, same=False, **kwargs):
        """One reading. ``same``: the camera sends its last picture again."""
        Clock.advance(after)
        self.camera_works(same)
        result = predictions(digits, dials, **kwargs)
        images = self.service.config["images"]
        if images["process_separate"]:  # the positions have the names of the images
            names = {f"digit_{i + 1}": name for i, name in enumerate(images["digits"])}
            names |= {f"analog_{i + 1}": name for i, name in enumerate(images["arrows"])}
            result = {names.get(p, p): {**r, "id": names.get(p, p)} for p, r in result.items()}
        self.service.run_inference = AsyncMock(return_value=result)
        await self.service.process_reading()
        await self.settle()

    def camera_works(self, same=False):
        """A live camera never sends the same bytes twice."""
        self.picture += not same
        aligned = AlignmentResult(success=True, image=MagicMock(), marker_confidences=[0.9, 0.9])
        self.service.fetch_whole_image = AsyncMock(return_value=b"jpeg %d" % self.picture)
        images = self.service.config["images"]
        parts = {name: (f"{name} {self.picture}".encode(), "digits") for name in images["digits"] + images["arrows"]}
        self.service.fetch_images = AsyncMock(return_value=parts)
        self.service.process_whole_image = MagicMock(return_value=({"digit_1": (b"d", "digits")}, aligned))

    async def fail(self, kind, after=300):
        """A reading that ends in the stage ``kind``: camera, alignment, recognition or internal."""
        Clock.advance(after)
        self.camera_works(same=kind == "camera")
        if kind == "camera":
            self.service.fetch_whole_image = AsyncMock(return_value=None)
        elif kind == "alignment":
            failed = AlignmentResult(
                success=False, error_reason="low_confidence", failed_marker=1, marker_confidences=[0.3, 0.9]
            )
            self.service.process_whole_image = MagicMock(return_value=(None, failed))
        elif kind == "recognition":
            self.service.run_inference = AsyncMock(side_effect=RuntimeError("model crashed"))
        else:
            self.service.run_inference = AsyncMock(return_value={"digit_1": {"class": "1"}})
        await self.service.process_reading()
        await self.settle()

    async def answer(self, payload):
        self.service._handle_confirmation_response(payload)
        await self.settle()

    async def time_out(self):
        self.service._do_confirmation_timeout()
        await self.settle()


@contextmanager
def bench(tmp_path, monkeypatch, **sections):
    """A started service, connected to a fake broker. Use it inside a running event loop."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    Clock.current = datetime_module.datetime(2026, 1, 5, 12, 0, 0)
    for module in CLOCK_MODULES:
        monkeypatch.setattr(module, "datetime", Clock)
    for module in MONOTONIC_MODULES:
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: Clock.monotonic))
    monkeypatch.setattr(watermeter_service, "CalibrationSession", MagicMock())
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    path = tmp_path / "config.yaml"
    path.write_text(config_text(tmp_path, **sections))
    client = MagicMock()
    client.is_connected.return_value = True
    b = Bench(path, client)
    monkeypatch.setattr(watermeter_service, "get_service", lambda: b.service)
    try:
        yield b
    finally:
        b.service._cancel_confirmation_timer()
        root.setLevel(level)
        root.handlers[:] = handlers
        monkeypatch.undo()
        time.tzset()


OK = ("0", "1", "2")
ALTERNATIVE = {"digit_3": [{"class": "2", "confidence": 0.4}]}


async def _step(b, name, after, **reading):
    """A step, or a first value, that counts with the third reading; ``after`` is the time of all three together."""
    for number in (1, 2):
        yield f"{name}, waits {number}", b.read(after=after // 3, **reading)
    yield name, b.read(after=after // 3, **reading)


async def _accepted_with_findings(b):
    async for step in _step(b, "first reading", 300):
        yield step
    yield "nothing to report", b.read(dials=("3.0", "0.1", "1.0", "0.0"))
    yield "dials do not match", b.read(dials=("3.5", "0.1", "1.0", "0.0"))
    yield "low confidence", b.read(dials=("3.0", "0.1", "1.0", "1.0"), confidence={"digit_3": 0.5, "analog_2": 0.41})
    yield "small step back", b.read(dials=("3.0", "0.1", "1.0", "0.0"))
    yield "half positions", b.read(dials=("3.1", "0.6", "6.0", "0.0"))
    yield "several findings", b.read(dials=("3.5", "0.6", "6.1", "1.0"), confidence={"analog_1": 0.3})


async def _rejected(b):
    async for step in _step(b, "accepted", 300):
        yield step
    for number in range(5):
        yield f"step back {number + 1}", b.read(dials=("2.0", "0.0", "0.0", "0.0"))
    yield "lower value taken over", b.read(dials=("2.0", "0.0", "0.0", "0.0"))
    yield "jump", b.read(digits=("0", "1", "5"), dials=("9.0", "0.0", "0.0", "0.0"))
    yield "digit between two", b.read(digits=("0", "4", "NAN"), dials=("2.0", "0.0", "0.0", "0.0"))
    yield "digit failed", b.read(digits=("0", "ERROR", "2"))
    yield "digit unreadable", b.read(digits=("0", "?", "2"))
    yield "digit missing", b.read(digits=("0", None, "2"))
    yield "dial failed", b.read(dials=("3.0", "ERROR", "0.0", "0.0"))
    yield "dial unreadable", b.read(dials=("3.0", "NaN", "0.0", "0.0"))
    yield "dial missing", b.read(dials=("3.0", None, "0.0", "0.0"))
    yield "accepted again", b.read(dials=("2.0", "0.0", "0.0", "0.0"))


async def _rolling_digit(b):
    yield "start value", b.start(12.98)
    yield "before the roll", b.read(dials=("9.9", "9.0", "0.0", "0.0"))
    yield "digit rolls late", b.read(dials=("0.0", "0.5", "5.0", "0.0"))
    yield "digit between two", b.read(digits=("0", "1", "NAN"), dials=("0.0", "0.6", "6.0", "0.0"))


async def _first_reading_unresolved(b):
    yield "no earlier value", b.read(digits=("0", "1", "NAN"))
    yield "last digit can be turning", b.read(dials=("9.5", "5.0", "0.0", "0.0"))


async def _higher_after_downtime(b):
    async for step in _step(b, "accepted", 300):
        yield step
    for number in range(6):
        yield f"higher {number + 1}", b.read(digits=("0", "1", "3"), dials=("5.0", "0.0", "0.0", "0.0"), after=3600)


async def _two_values_after_downtime(b):
    async for step in _step(b, "accepted", 300):
        yield step
    yield "two values possible", b.read(digits=("0", "1", "4"), dials=("9.5", "5.0", "0.0", "0.0"), after=5 * 86400)


async def _consumption(b):
    async for step in _step(b, "accepted", 300):
        yield step
    async for step in _step(b, "high without history", 60, dials=("4.0", "0.0", "0.0", "0.0")):
        yield step
    yield "running on", b.read(dials=("4.5", "5.0", "0.0", "0.0"), after=900)
    yield "leak", b.read(dials=("5.0", "0.0", "0.0", "0.0"), after=900)
    yield "much later", b.read(dials=("5.0", "0.1", "1.0", "0.0"), after=360000)
    async for step in _step(b, "spike", 60, dials=("6.0", "0.0", "0.0", "0.0")):
        yield step


async def _too_fast(b):
    async for step in _step(b, "accepted", 300):
        yield step
    async for step in _step(b, "fast", 60, dials=("4.0", "0.0", "0.0", "0.0")):
        yield step
    yield "too fast on average", b.read(dials=("5.0", "0.0", "0.0", "0.0"), after=60)


async def _corrected(b):
    async for step in _step(b, "accepted", 300):
        yield step
    yield "digit corrected", b.read(digits=("0", "1", "1"), confidence={"digit_3": 0.5}, top_k=ALTERNATIVE)
    alternative = {"analog_1": [{"class": "3.1", "confidence": 0.4}]}
    yield "dial corrected", b.read(dials=("2.1", "0.0", "0.0", "0.0"), confidence={"analog_1": 0.5}, top_k=alternative)


async def _confirmation(b):
    odd = {"digits": OK, "dials": ("3.6", "0.1", "1.0", "0.0")}
    async for step in _step(b, "accepted", 300):
        yield step
    async for step in _step(b, "waiting", 300, **odd):
        yield step
    yield "skipped while waiting", b.read()
    yield "confirmed", b.answer("confirm")
    yield "waiting again", b.read(digits=OK, dials=("3.6", "0.2", "2.0", "0.0"))
    yield "declined", b.answer("reject")
    yield "waiting for the third time", b.read(digits=OK, dials=("3.6", "0.3", "3.0", "0.0"))
    yield "corrected by hand", b.answer("correct:12.3040")
    async for step in _step(b, "waiting for the fourth time", 300, dials=("3.6", "0.6", "6.0", "0.0")):
        yield step
    yield "timed out", b.time_out()


async def _failures(b):
    async for step in _step(b, "accepted", 300):
        yield step
    for kind in ("camera", "alignment", "recognition", "internal"):
        yield kind, b.fail(kind)
    yield "manual value", b.service.set_manual_value(20.5)
    yield "reading below the manual value", b.read()
    yield "reset", b.service.reset_previous_value()
    async for step in _step(b, "first after the reset", 300):
        yield step


async def _after_manual_value(b):
    yield "manual value", b.service.set_manual_value(12.3)
    async for step in _step(b, "high without history", 60, dials=("4.0", "0.0", "0.0", "0.0")):
        yield step


async def _confirmation_without_broker(b):
    async for step in _step(b, "accepted", 300):
        yield step
    b.client.is_connected.return_value = False
    async for step in _step(b, "cannot be asked", 300, dials=("3.6", "0.1", "1.0", "0.0")):
        yield step


SIGNALS = {"enabled": True, "min_signal_agreement": 1}
SCENARIOS = {
    "accepted with findings": (_accepted_with_findings, {"plausibility": {"enable_consistency_check": True}}),
    "rejected": (_rejected, {}),
    "rolling digit": (_rolling_digit, {}),
    "first reading unresolved": (_first_reading_unresolved, {}),
    "higher after downtime": (_higher_after_downtime, {}),
    "two values after downtime": (_two_values_after_downtime, {}),
    "consumption": (_consumption, {}),
    "too fast": (_too_fast, {}),
    "corrected": (_corrected, {"correction": SIGNALS}),
    "confirmation": (_confirmation, {"confirmation": {"enabled": True}}),
    "failures": (_failures, {}),
    "after a manual value": (_after_manual_value, {}),
    "confirmation without broker": (_confirmation_without_broker, {"confirmation": {"enabled": True}}),
}


def run_scenarios(tmp_path, monkeypatch, visit):
    """Run all scenarios and call ``visit(scenario, step, bench)`` after each step."""

    async def run(name, scenario, sections):
        folder = tmp_path / name.replace(" ", "_")
        folder.mkdir()
        with monkeypatch.context() as patches, bench(folder, patches, **sections) as b:
            async for step, action in scenario(b):
                b.client.publish.reset_mock()
                await action
                visit(name, step, b)

    for name, (scenario, sections) in SCENARIOS.items():
        asyncio.run(run(name, scenario, sections))
