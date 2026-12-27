"""A calibration that does not fit is noticed before it makes the value wrong. All values are invented."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.unit.reading_scenarios import bench, dials, digits
from watermeter import watermeter_service
from watermeter.dial_fit import RUN, DialFit

IDS = ["analog_1", "analog_2", "analog_3", "analog_4"]
CONFIG = {"images": {}, "detection": {"digits": {"count": 3}, "analogs": {"count": 4}}}


class Detector:
    """What ``CalibratedArrowDetector`` says about itself."""

    def __init__(self, ids=tuple(IDS)):
        self.calibrated_ids = list(ids)
        self.no_needle_ids = frozenset()


def off(by, value=12.3456, dial=0):
    """Needle positions for a value, with one dial read wrong."""
    arrows = [value * 10 ** (i + 1) % 10 for i in range(4)]
    arrows[dial] = (arrows[dial] + by) % 10
    return {"arrows": arrows}


def watch(*errors, fit=None, detector=None, **kwargs):
    fit, detector = fit or DialFit(), detector or Detector()
    for by in errors:
        fit.observe(detector, CONFIG, off(by, **kwargs))
    return fit, detector


@pytest.mark.parametrize("value", [12.3456, 12.0004, 12.9996, 0.0004])
@pytest.mark.parametrize("dial", [0, 1, 2])
@pytest.mark.parametrize("by", [-0.27, 0.27])
def test_ten_readings_make_a_misfit(by, dial, value):
    fit, detector = watch(*[by] * (RUN - 1), value=value, dial=dial)
    assert fit.misfit(detector) == ()
    watch(by, fit=fit, detector=detector, value=value, dial=dial)
    ((rid, difference),) = fit.misfit(detector)
    assert rid == IDS[dial] and difference == pytest.approx(by, abs=0.01)
    assert fit.contradiction(detector) is None


def test_normal_play_single_misreadings_and_changing_directions_are_no_misfit():
    for errors in ([0.15] * 50, [0.3] * 9 + [0.1] + [0.3] * 9, [0.25, -0.25] * 20):
        fit, detector = watch(*errors)
        assert fit.misfit(detector) == () and fit.contradiction(detector) is None


def test_misfit_stays_where_the_needle_is_read_right():
    fit, detector = watch(*[-0.27] * RUN, *[0.0] * 50)
    assert fit.misfit(detector)[0][0] == "analog_1"


@pytest.mark.parametrize("errors", [[0.4] * RUN, [-0.4] * RUN, [0.48, -0.48] * 5])
def test_strong_contradiction_starts_and_ends(errors):
    fit, detector = watch(*errors[:-1])
    assert fit.contradiction(detector) is None
    watch(errors[-1], fit=fit, detector=detector)
    found = fit.contradiction(detector)
    assert (found.dial, found.neighbour, found.step) == ("A1", "A2", "0.1") and found.difference >= 0.4
    watch(*[0.1] * (RUN - 1), 0.4, *[0.1] * (RUN - 1), fit=fit, detector=detector)
    assert fit.contradiction(detector) is not None
    watch(0.1, fit=fit, detector=detector)
    assert fit.contradiction(detector) is None


def test_new_calibration_starts_again():
    fit, _ = watch(*[0.4] * RUN)
    new = Detector()
    assert fit.misfit(new) == () and fit.contradiction(new) is None and fit.misfit(None) == ()
    watch(*[0.4] * (RUN - 1), fit=fit, detector=new)
    assert fit.misfit(new) == ()


def test_dials_without_a_valid_calibration_are_left_out():
    fit, detector = watch(*[0.4] * RUN)
    detector.calibrated_ids.remove("analog_1")  # its box was moved
    assert fit.misfit(detector) == () and fit.contradiction(detector) is None
    detector.calibrated_ids.append("analog_1")
    watch(0.4, fit=DialFit(), detector=Detector(()))
    for reader in (None, object()):  # other modes
        fit = DialFit()
        for _ in range(RUN):
            fit.observe(reader, CONFIG, off(0.4))
        assert fit.misfit(reader) == () and fit.contradiction(reader) is None


STRANGE = [
    {},
    {"arrows": None},
    {"arrows": []},
    {"arrows": [1.0, 2.0]},
    {"arrows": [float("nan")] * 4},
    {"arrows": [float("inf"), 1.0, 1.0, 1.0]},
    {"arrows": ["x", None, 1.0, 1.0]},
    {"arrows": 5},
    None,
]


@pytest.mark.parametrize("raw", STRANGE)
def test_strange_readings_never_raise_and_never_count(raw):
    fit, detector = watch(*[0.4] * (RUN - 1))
    fit.observe(detector, CONFIG, raw)
    assert fit.misfit(detector) == () and fit.contradiction(detector) is None
    watch(*[0.4] * RUN, fit=fit, detector=detector)
    assert fit.contradiction(detector) is not None


@pytest.mark.parametrize("config", [{}, None, {"images": {}, "detection": {"analogs": {"count": 1}}}])
def test_strange_configs_never_raise(config):
    fit = DialFit()
    for _ in range(RUN):
        fit.observe(Detector(), config, {"arrows": [1.4]})
    assert fit.misfit(Detector()) == ()


# ----- In the running service -----


@pytest.fixture
def calibrated(monkeypatch):
    """The service believes that the dials are read by this detector."""
    detector = Detector()
    real = watermeter_service.get_inference_service

    class Service:
        def __getattr__(self, name):
            return getattr(real(), name)

        def get_classifier(self, _kind):
            return detector

    monkeypatch.setattr(watermeter_service, "get_inference_service", Service)
    return detector


async def read(b, by, times=RUN, value=12.34, **kwargs):
    """Readings with the first dial read wrong; the view of Home after them."""
    first, *rest = dials(value)
    for _ in range(times):
        await b.read(digits(value), (f"{(float(first) + by) % 10:.2f}", *rest), **kwargs)
    return b.service.reading_view()


def run(tmp_path, monkeypatch, scenario, **sections):
    async def main():
        with bench(tmp_path, monkeypatch, **sections) as b:
            await b.start(12.34)
            await scenario(b)

    asyncio.run(main())


@pytest.mark.parametrize("confirmation", [False, True])
def test_note_on_home_changes_nothing_else(tmp_path, monkeypatch, calibrated, confirmation):
    async def scenario(b):
        before = await read(b, -0.27, RUN - 1)
        messages = len(b.sent())
        after = await read(b, -0.27, 1)
        assert before.dials is None and after.dials.title == "The calibration of A1 does not fit."
        assert after.status == before.status and after.status.state == "accepted"
        assert not b.service.refresh_health().problem and b.service.current_state["warnings"] == []
        assert len(b.sent()) == messages + 1  # accepted and sent as ever
        assert "calibration" not in str(b.sent()[-1]).lower()

    run(tmp_path, monkeypatch, scenario, confirmation={"enabled": confirmation})


def test_problem_and_its_end(tmp_path, monkeypatch, calibrated):
    async def scenario(b):
        await read(b, 0.41, RUN - 1)
        assert not b.service.refresh_health().problem
        messages = len(b.sent())
        view = await read(b, 0.41, 1)
        health = b.service.refresh_health()
        assert health.reason == "dials_contradict" and "A1 has contradicted A2 by 0.41" in health.message
        assert view.status.state == "fault" and view.status.button.href == "/calibration" and view.dials is None
        assert "Readings are still accepted" in view.status.text
        assert len(b.sent()) == messages + 1 and b.service.current_state["total_value"] == 12.34
        b.service._mqtt._availability_topic = "watermeter/availability"  # set by a real connection
        b.service.update_health()
        sent = [str(call.args[1]) for call in b.client.publish.call_args_list]
        assert "dials_contradict" in [text for text in sent if "last_good_reading" in text][-1]
        await b.fail("camera")
        assert "camera" in b.service.refresh_health().message
        view = await read(b, 0.0)
        assert not b.service.refresh_health().problem and "A1" in view.dials.title  # wrong elsewhere on the scale

    run(tmp_path, monkeypatch, scenario)


def test_repeated_image_counts_once(tmp_path, monkeypatch, calibrated):
    async def scenario(b):
        await read(b, -0.27, 1)
        assert (await read(b, -0.27, 3 * RUN, same=True, after=10)).dials is None

    run(tmp_path, monkeypatch, scenario)


def test_other_modes_are_not_watched(tmp_path, monkeypatch, calibrated):
    async def scenario(b):
        assert (await read(b, 0.41)).dials is None and not b.service.refresh_health().problem

    run(tmp_path, monkeypatch, scenario, inference={"arrows_mode": "opencv"})


def test_a_missing_detector_fails_no_reading(tmp_path, monkeypatch):
    async def scenario(b):
        monkeypatch.setattr(watermeter_service, "get_inference_service", lambda: SimpleNamespace(models_loaded=True))
        view = await read(b, 0.41)
        assert b.service.current_state["status"] in ("ok", "warning") and view.dials is None

    run(tmp_path, monkeypatch, scenario)


def test_a_fault_in_the_watch_fails_no_reading(tmp_path, monkeypatch, calibrated):
    async def scenario(b):
        monkeypatch.setattr("watermeter.dial_fit.expected_arrows", lambda *_: 1 / 0)
        await read(b, 0.41)
        assert b.service.current_state["status"] in ("ok", "warning") and not b.service.refresh_health().problem

    run(tmp_path, monkeypatch, scenario)
