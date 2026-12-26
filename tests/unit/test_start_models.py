"""Start models are recognised by their weights and cannot give the first value. All meter values are invented."""

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

from tests.unit.reading_scenarios import dials
from tests.unit.test_published_value import read, run, stored, usage
from tests.unit.test_reading_after_gap import HOURS, problem, status_text
from tests.unit.test_reading_view import make_state, view, words
from watermeter import start_models
from watermeter.health import HealthLimits, HealthSnapshot, evaluate
from watermeter.routes import pages
from watermeter.start_models import active_start_models, is_start_model

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = {t: next((ROOT / "pretrained" / t).glob("*.xml")) for t in ("digits", "arrows")}
ENTER = "nter the value of the meter"
MISREAD = {"digits": ("0", "8", "8"), "dials": dials(33.333)}  # the meter stands at 33.333


def install(folder, model_type="digits", name="my_model"):
    """A shipped model as an old install has it: copied, here also renamed and without metadata."""
    path = folder / name / f"{name}.xml"
    path.parent.mkdir(parents=True)
    shutil.copy(SHIPPED[model_type], path)
    shutil.copy(SHIPPED[model_type].with_suffix(".bin"), path.with_suffix(".bin"))
    return path


def own_model(folder, name="efficientnet_lite0_20260217"):
    """Name and size of the start model, other weights."""
    path = install(folder, name=name)
    weights = bytearray(path.with_suffix(".bin").read_bytes())
    weights[1000] ^= 1
    path.with_suffix(".bin").write_bytes(weights)
    return path


def with_digits_model(path, **sections):
    return {"inference": {"digits_model": str(path)}, **sections}


# ----- Which models -----


@pytest.mark.parametrize("model_type", ["digits", "arrows"])
def test_every_shipped_model_is_known(model_type):
    """Whoever ships another model adds its hash and keeps the old ones: old installs keep the old files."""
    weights = list((ROOT / "pretrained" / model_type).glob("*.bin"))
    assert weights and all(is_start_model(path) for path in weights)


def test_copy_in_an_old_install_is_known(tmp_path):
    assert is_start_model(install(tmp_path))


def test_other_weights_with_the_same_name_and_size_are_an_own_model(tmp_path):
    path = own_model(tmp_path)
    assert path.with_suffix(".bin").stat().st_size == SHIPPED["digits"].with_suffix(".bin").stat().st_size
    assert not is_start_model(path)


def test_file_that_was_replaced_is_looked_at_again(tmp_path):
    path = install(tmp_path)
    assert is_start_model(path)
    path.with_suffix(".bin").write_bytes(b"trained")
    assert not is_start_model(path)


def test_only_files_of_the_right_size_are_read(tmp_path, monkeypatch):
    (tmp_path / "large.bin").write_bytes(b"x" * 100)
    monkeypatch.setattr(start_models, "_digest", lambda *a: pytest.fail("read"))
    assert not is_start_model(tmp_path / "large.xml")


@pytest.mark.parametrize("path", ["", None, "/nowhere/model.xml", 7])
def test_missing_model(path):
    assert is_start_model(path) is False


def test_dial_model_counts_only_if_it_reads(tmp_path):
    inference = {"digits_model": str(own_model(tmp_path / "d")), "arrows_model": str(install(tmp_path / "a", "arrows"))}
    assert active_start_models({"inference": inference}) == ("arrows",)
    assert active_start_models({"inference": {**inference, "arrows_mode": "model"}}) == ("arrows",)
    assert active_start_models({"inference": {**inference, "arrows_mode": "unknown"}}) == ("arrows",)  # it reads
    for mode in ("opencv", "calibrated"):
        assert active_start_models({"inference": {**inference, "arrows_mode": mode}}) == ()
    assert active_start_models({}) == active_start_models({"inference": None}) == ()


# ----- The first value -----


def test_repeated_mistake_never_becomes_the_first_value(tmp_path, monkeypatch):
    async def scenario(b):
        for number in range(1, 13):
            await b.read(**MISREAD, after=60)
            assert b.service.previous_value is None and b.sent() == []
            assert ENTER in status_text(b) and "start model" in status_text(b)
            assert "three readings" not in status_text(b) and "agree" not in status_text(b)
            assert problem(b) is (number >= 10)
        health = b.service.refresh_health()
        assert health.reason == "rejected_repeatedly" and "start model" in health.message
        assert b.service.current_state["findings"][0]["kind"] == "first_value_by_hand"

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_rare_readings_become_a_problem_by_the_age(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(**MISREAD, after=600)
        assert not problem(b)
        await b.read(**MISREAD, after=1500)
        assert b.service.refresh_health().reason == "reading_too_old" and ENTER in status_text(b)

    trigger = {"trigger": {"mode": "cyclic", "cyclic_interval": 300}}
    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path), **trigger))


def test_entered_value_counts_and_then_the_normal_rules_apply(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(**MISREAD)
        await b.start(33.333)
        assert usage(b) == stored(tmp_path)["previous_value"] == 33.333 and not problem(b)
        await read(b, 33.34)
        assert usage(b) == 33.34
        await b.read(**MISREAD)
        assert usage(b) == 33.34 and b.service.current_state["status"] == "rejected"

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_update_of_an_install_with_a_value_changes_nothing(tmp_path, monkeypatch):
    async def scenario(b):
        assert b.service.previous_value == 12.3
        for number in range(12):
            await read(b, 12.3 + number / 1000, after=HOURS)
            assert not problem(b) and b.service.current_state["status"] == "ok"
        assert usage(b) == 12.311

    state = {"previous_value": 12.3, "last_update_time": datetime(2026, 1, 5, 11, 0).isoformat()}
    run(tmp_path, monkeypatch, scenario, state=state, **with_digits_model(install(tmp_path)))


def test_own_model_gives_the_first_value_as_before(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.3, times=2)
        assert "1 more reading " in status_text(b)
        await read(b, 12.3)
        assert usage(b) == 12.3 and b.service.reading_view().start_models == ""

    run(tmp_path, monkeypatch, scenario, **with_digits_model(own_model(tmp_path)))


def test_activating_an_own_model_ends_the_rule(tmp_path, monkeypatch):
    async def scenario(b):
        await read(b, 12.3, times=3)
        assert b.service.previous_value is None
        b.service.config["inference"]["digits_model"] = str(own_model(tmp_path / "own"))
        assert "three readings in a row agree" in status_text(b), "at once, although the finding is older"
        await read(b, 12.3, times=3)
        assert usage(b) == 12.3

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_after_a_reset(tmp_path, monkeypatch):
    async def scenario(b):
        await b.start(12.3)
        await b.service.reset_previous_value()
        text = status_text(b)
        assert ENTER in text and "start model" in text and "agree" not in text
        await read(b, 0.34, times=4)
        assert b.service.previous_value is None

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_lost_value(tmp_path, monkeypatch):
    async def scenario(b):
        health = b.service.refresh_health()
        assert health.reason == "value_lost" and ENTER in health.hint
        assert "start model" in health.hint and "agree" not in health.hint
        await read(b, 12.3, times=4)
        assert b.service.previous_value is None
        await b.start(12.3)
        assert not problem(b)

    (tmp_path / "state.json").write_text("{")
    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_unreadable_digit_also_names_the_rule(tmp_path, monkeypatch):
    async def scenario(b):
        await b.read(digits=("0", "1", "NAN"), dials=dials(12.95))
        assert ENTER in status_text(b) and "start model" in status_text(b) and "agree" not in status_text(b)

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_before_the_first_reading():
    status = view(make_state(status="idle"), value=None, start_models=("digits",)).status
    assert ENTER in words(status) and "start model" in words(status)
    assert "Read now" in view(make_state(status="idle"), value=None).status.action


def test_images_for_the_training_are_still_saved(tmp_path, monkeypatch):
    async def scenario(b):
        saved = []
        b.service.training_images.save = lambda config, predictions: saved.append(len(predictions))
        await b.read(**MISREAD)
        assert saved == [7]

    run(tmp_path, monkeypatch, scenario, **with_digits_model(install(tmp_path)))


def test_hint_of_a_lost_value_with_an_own_model_stays():
    lost = HealthSnapshot(
        pipeline_status="OK", last_good_reading=None, reading_age_s=None, uptime_s=10, value_lost=True
    )
    assert "three readings in a row agree" in evaluate(lost, HealthLimits(1800, 10, False), datetime.now()).hint


# ----- The note -----


@pytest.mark.parametrize(
    "types, named",
    [
        (("digits",), "The digits are read"),
        (("arrows",), "The dials are read"),
        (("digits", "arrows"), "digits and dials"),
    ],
)
def test_note_names_what_is_read_and_changes_no_status(types, named):
    plain, noted = view(make_state()), view(make_state(), start_models=types)
    assert plain.start_models == "" and named in noted.start_models and "collecting" in noted.start_models
    assert plain.status == noted.status and noted.status.state == "accepted"


@pytest.fixture
def real_pages(test_client, monkeypatch):
    templates = Jinja2Templates(directory=str(ROOT / "watermeter" / "templates"))
    pages.register_template_globals(templates)
    monkeypatch.setattr(pages, "templates", templates)


@pytest.mark.usefixtures("real_pages")
def test_home_shows_the_note_beside_the_status(test_client, mock_service):
    mock_service.reading_view.return_value = view(make_state(), value=None, start_models=("digits",))
    page = test_client.get("/api/status/html").text
    assert page.count('class="wm-status') == 1 and "start-models" in page
    assert 'id="enter-value"' in page and "After you have entered the value" in page
    for target in ("/label", "/training"):
        assert f'href="{target}"' in page
    mock_service.reading_view.return_value = view(make_state())
    assert "start-models" not in test_client.get("/api/status/html").text


@pytest.mark.usefixtures("real_pages")
def test_end_of_the_setup(test_client, mock_service, tmp_path):
    def complete():
        page = test_client.get("/roi-config?setup=1").text
        section = re.search(r'<section id="setup-complete".*?</section>', page, re.S).group(0)
        return section, re.sub(r"<[^>]+>", "", section)

    _, text = complete()
    assert "three readings in a row agree" in text and "start model" not in text
    mock_service.config["inference"] = {"digits_model": str(install(tmp_path / "models"))}
    section, text = complete()
    assert "enter the value that your meter shows" in text and "start model" in text and "agree" not in text
    links = re.findall(r'href="([^"]+)"', section)
    assert links[0] == "/", "the value comes first, and Home asks for it"
    assert 'href="/label"' in section and 'href="/training"' in section


def test_model_list_marks_start_models(test_client, mock_service, tmp_path, monkeypatch):
    from watermeter import model_manager
    from watermeter.routes import models

    manager = model_manager.ModelManager(str(tmp_path / "models"))
    folder = tmp_path / "models" / "digits"
    for path in (install(folder, name="renamed"), own_model(folder)):
        (path.parent / "metadata.json").write_text(json.dumps({"notes": "Bootstrap model"}))
    monkeypatch.setattr(models, "get_model_manager", lambda: manager)
    for url in ("/api/models", "/api/models?model_type=digits"):
        listed = test_client.get(url).json()["models"]
        listed = listed["digits"] if isinstance(listed, dict) else listed
        assert {m["id"]: m["start_model"] for m in listed} == {"renamed": True, "efficientnet_lite0_20260217": False}
    assert test_client.post("/api/models/digits/renamed/archive").json()["success"]
    assert "start_model" not in json.loads((folder / "renamed" / "metadata.json").read_text())
