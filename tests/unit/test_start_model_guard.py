"""With a start model, readings do not move the value by what a misread digit can cause. All meter values are invented."""

import pytest

from tests.unit.reading_scenarios import dials, digits
from tests.unit.test_published_value import read, run, stored, usage
from tests.unit.test_reading_after_gap import DAYS, HOURS, problem, status_text
from tests.unit.test_reading_view import make_state, view
from tests.unit.test_start_models import (  # noqa: F401 - real_pages is a fixture
    install,
    own_model,
    real_pages,
    with_digits_model,
)

LOOSE = {"max_rate_per_reading": 5.0, "max_rate_per_hour": 100.0}
OFF = {"enable_rate_limit": False, "enable_reverse_detection": False}


@pytest.fixture
def start_model(tmp_path):
    return with_digits_model(install(tmp_path))


def shown(value, wrong=None):
    """What the model reads: ``wrong`` replaces digits by position, e.g. {2: {"4": "3"}}."""
    read_digits = [(wrong or {}).get(i, {}).get(d, d) for i, d in enumerate(digits(value))]
    return {"digits": tuple(read_digits), "dials": dials(value)}


async def keeps(b, value, misread, readings, after, use=0.0):
    """The meter goes on from ``value``; the last value stays, and the problem comes and stays."""
    meter = value
    for number in range(1, readings + 1):
        meter = round(meter + use, 4)
        await b.read(**shown(meter, misread), after=after)
        assert b.service.previous_value == value, (number, meter)
        if number >= 10:
            assert problem(b), number
    assert usage(b) == value


@pytest.mark.parametrize("plausibility", [{}, LOOSE, OFF], ids=["shipped", "loose", "off"])
@pytest.mark.parametrize("after", [300, HOURS, 6 * HOURS])
@pytest.mark.parametrize(
    "misread",
    [{2: {"3": "2"}}, {2: {"3": "4"}}, {2: {"3": "8"}}, {1: {"3": "2"}}, {1: {"3": "8"}}, {0: {"0": "1"}}],
    ids=["one low", "one high", "five high", "tens low", "tens high", "hundreds high"],
)
def test_the_same_misreading_for_two_days(tmp_path, monkeypatch, start_model, misread, after, plausibility):
    async def scenario(b):
        await b.start(33.333)
        await keeps(b, 33.333, misread, max(12, 2 * DAYS // after), after)
        assert "the recognition misreads it" in status_text(b)

    run(tmp_path, monkeypatch, scenario, **start_model, plausibility=plausibility)


@pytest.mark.parametrize("plausibility", [{}, OFF], ids=["shipped", "off"])
@pytest.mark.parametrize("misread", [{"3": "2"}, {"3": "4"}])
def test_misreading_while_water_flows(tmp_path, monkeypatch, start_model, misread, plausibility):
    """With 0.5 m³ of use, a digit that is one too low comes close to the last value again."""

    async def scenario(b):
        await b.start(33.25)
        for after, readings, use in ((300, 6, 0.0), (1800, 88, 0.01)):
            await keeps(b, 33.25, {2: misread}, readings, after, use)

    run(tmp_path, monkeypatch, scenario, **start_model, plausibility=plausibility)


def test_misread_value_that_passes_the_last_one(tmp_path, monkeypatch, start_model):
    """4 is read as 3. The step across zero was large, so the reading starts 0.7 too low and passes 33.95 at 34.95."""

    async def scenario(b):
        await b.start(33.95)
        for hundredths in range(3425, 3500):
            await b.read(**shown(hundredths / 100, {2: {"4": "3"}}), after=600)
            assert b.service.previous_value == 33.95, hundredths
        assert problem(b) and "much too low" in status_text(b)
        await read(b, 35.3, times=8)
        assert b.service.previous_value == 33.95 and problem(b)
        await b.start(35.3)
        await read(b, 35.31)
        assert usage(b) == 35.31 and not problem(b)

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_single_mistake_does_not_stop_the_right_readings(tmp_path, monkeypatch, start_model):
    async def scenario(b):
        await b.start(33.33)
        for wrong in ({2: {"3": "2"}}, {1: {"3": "8"}}, {2: {"3": "4"}}):
            meter = round(b.service.previous_value + 0.01, 4)
            await b.read(**shown(meter, wrong))
            await read(b, meter)
            assert usage(b) == meter

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_normal_use(tmp_path, monkeypatch, start_model):
    async def scenario(b):
        await b.start(33.7)
        for number in range(1, 60):
            await read(b, round(33.7 + number * 0.03, 4))
            assert usage(b) == round(33.7 + number * 0.03, 4) and not problem(b)

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_fast_flow_counts_with_the_third_reading(tmp_path, monkeypatch, start_model):
    async def scenario(b):
        await b.start(33.3)
        await read(b, 33.44, 33.58, 33.72)
        assert usage(b) == 33.72

    run(tmp_path, monkeypatch, scenario, **start_model)


@pytest.mark.parametrize("step", [-0.1, -0.3, 0.3])
def test_small_correction_of_a_dial(tmp_path, monkeypatch, start_model, step):
    async def scenario(b):
        await b.start(33.55)
        await read(b, round(33.55 + step, 4), times=6)
        assert b.service.previous_value == round(33.55 + step, 4)

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_value_that_is_a_little_too_high_ends_with_the_use(tmp_path, monkeypatch, start_model):
    """After a longer time the readings may as well be one digit too low, so they only count when they pass it."""

    async def scenario(b):
        await b.start(33.55)
        await read(b, 33.45, times=8, after=2 * HOURS)
        assert b.service.previous_value == 33.55
        await read(b, 33.5, 33.54, 33.56)
        assert usage(b) == 33.56

    run(tmp_path, monkeypatch, scenario, **start_model)


@pytest.mark.parametrize("known_age", [True, False])
def test_after_a_restart(tmp_path, monkeypatch, start_model, known_age):
    async def scenario(b):
        await b.read(**shown(34.6, {2: {"4": "3"}}))
        for _ in range(8):
            await b.read(**shown(34.6, {2: {"4": "3"}}))
        assert b.service.previous_value == 33.95
        b.restart()
        for _ in range(8):
            await b.read(**shown(34.6, {2: {"4": "3"}}))
        assert b.service.previous_value == stored(tmp_path)["previous_value"] == 33.95

    state = {"previous_value": 33.95, "last_update_time": "2026-01-05T08:00:00" if known_age else "2027-01-05T08:00:00"}
    run(tmp_path, monkeypatch, scenario, state=state, **start_model)


@pytest.mark.parametrize("use, counts", [(0.4, True), (0.8, False), (3.0, False)])
def test_use_during_a_downtime(tmp_path, monkeypatch, start_model, use, counts):
    async def scenario(b):
        await b.start(33.3)
        after = round(33.3 + use, 4)
        await read(b, after, after=5 * DAYS)
        await read(b, after, times=9)
        assert (usage(b) == after, problem(b)) == (counts, not counts)
        await b.start(after)
        await read(b, after)
        assert usage(b) == after and not problem(b)

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_rollover(tmp_path, monkeypatch, start_model):
    async def scenario(b):
        await b.start(999.95)
        await read(b, 1000.02)
        assert b.service.previous_value == 0.02
        await b.start(995.4)
        await keeps(b, 995.4, {0: {"9": "0"}}, 12, HOURS)

    run(tmp_path, monkeypatch, scenario, **start_model)


def test_own_model_moves_the_value_as_before(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(33.33)
        await read(b, 32.33, times=6)
        assert b.service.previous_value == 32.33
        await read(b, 34.4, after=5 * DAYS)
        await read(b, 34.4, times=5)
        assert b.service.previous_value == 34.4

    run(tmp_path, monkeypatch, scenario, **with_digits_model(own_model(tmp_path)))


def test_meter_without_dials(tmp_path, monkeypatch, start_model):
    """One unit is normal use there and cannot be told from a misread last digit; everything else can."""

    async def scenario(b):
        async def show(value, times=8):
            for _ in range(times):
                await b.read(digits=digits(value), dials=(), after=HOURS)

        await b.start(33)
        await show(34)
        assert b.service.previous_value == 34
        for value in (33, 38, 84, 24):
            await show(value, 12)
            assert b.service.previous_value == 34 and problem(b)

    detection = {"analogs": {"count": 0, "rois": []}}
    run(tmp_path, monkeypatch, scenario, **start_model, detection=detection)


@pytest.mark.usefixtures("real_pages")
@pytest.mark.parametrize("value, asks", [(None, True), (33.33, False)])
def test_note_asks_for_the_value_only_if_there_is_none(test_client, mock_service, value, asks):
    mock_service.reading_view.return_value = view(make_state(), value=value, start_models=("digits",))
    note = test_client.get("/api/status/html").text.split('class="start-models"')[1].split("</aside>")[0]
    assert ("entered the value of the meter" in note) is asks and "/label" in note and "/training" in note
