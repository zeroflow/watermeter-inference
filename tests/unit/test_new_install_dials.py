"""New installs read the dials in the calibrated mode, existing ones stay as they are. All values are invented."""

import base64
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi.templating import Jinja2Templates

from tests.unit.synthetic_dial import render_dial
from tests.unit.test_reading_view import make_state, view
from watermeter import watermeter_service
from watermeter.config_utils import get_config_schema, validate_config
from watermeter.position_utils import DialDoubts
from watermeter.routes import pages
from watermeter.start_models import active_start_models

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = (ROOT / "config.yaml").read_text()
WITHOUT_MODE = "".join(line for line in SHIPPED.splitlines(True) if not line.startswith("  arrows_mode:"))
ROI = {"x": 0.1, "y": 0.2, "width": 0.15, "height": 0.17}
LOW = (("analog_1", -0.27),)
DIALS = ("analog_1", "analog_2", "analog_3", "analog_4")


@pytest.fixture
def cv2():
    import cv2 as real

    return real


@pytest.fixture
def ca(cv2, tmp_path, monkeypatch):
    import watermeter.calibrated_arrows as module

    monkeypatch.setattr(module, "CALIBRATION_DIR", tmp_path)
    return module


def config_with(dials=1, **images):
    return {"images": images, "detection": {"analogs": {"rois": [ROI] * dials}}, "inference": {}}


def without_needle(cv2):
    """A dial whose needle is black, with a little red print."""
    image = render_dial(cv2, None)
    cv2.line(image, (145, 141), (145, 60), (25, 25, 25), 20)
    image[200:210, 60:80] = (40, 40, 200)
    return image


# ----- New and existing installs -----


def test_shipped_config_starts_calibrated():
    config = yaml.safe_load(SHIPPED)
    assert config["inference"]["arrows_mode"] == "calibrated"
    assert validate_config(SHIPPED)["valid"]


def test_config_without_the_setting_reads_with_the_model(ca, monkeypatch):
    from watermeter import inference

    config = yaml.safe_load(WITHOUT_MODE)
    assert "arrows_mode" not in config["inference"]
    assert inference._create_arrows_backend(config) is None
    assert get_config_schema()["properties"]["inference"]["properties"]["arrows_mode"]["default"] == "model"
    monkeypatch.setattr(watermeter_service, "get_service", lambda: MagicMock(config=config))
    assert pages.current_arrows_mode() == "model"
    config["inference"]["arrows_model"] = str(next((ROOT / "pretrained" / "arrows").glob("*.xml")))
    assert active_start_models(config) == ("arrows",)


def first_start(tmp_path, config, models=True):
    """Runs docker-init.sh with its folders below ``tmp_path``. Returns config.yaml afterwards."""
    folders = {f"/{name}": tmp_path / name for name in ("config_default", "config", "app")}
    for folder in folders.values():
        folder.mkdir()
    (tmp_path / "config_default" / "config.yaml").write_text(SHIPPED)
    if config is not None:
        (tmp_path / "config" / "config.yaml").write_text(config)
    for kind in ("digits", "arrows"):
        (tmp_path / "app" / "models" / kind).mkdir(parents=True)
        if models:
            (tmp_path / "app" / "models" / kind / "own").mkdir()
        selected = tmp_path / "app" / kind / "selected"
        selected.mkdir(parents=True)
        (selected / "start.xml").write_text("")
    script = (ROOT / "docker-init.sh").read_text()
    script = script.replace("/docker-set-model.py", str(ROOT / "docker-set-model.py")).replace(
        "python3", sys.executable
    )
    for name, folder in folders.items():
        script = script.replace(f"{name}/", f"{folder}/")
    result = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return (tmp_path / "config" / "config.yaml").read_text()


def test_first_start_installs_the_calibrated_mode(tmp_path):
    inference = yaml.safe_load(first_start(tmp_path, None, models=False))["inference"]
    assert inference["arrows_mode"] == "calibrated"
    assert inference["arrows_model"].endswith("/start/start.xml")


@pytest.mark.parametrize("old", [WITHOUT_MODE, SHIPPED.replace('"calibrated"\n', '"model"\n'), "inference: {}\n"])
def test_update_does_not_touch_an_existing_config(tmp_path, old):
    assert first_start(tmp_path, old) == old


def test_update_without_models_writes_only_their_paths(tmp_path):
    new = first_start(tmp_path, WITHOUT_MODE, models=False)
    changed = [line for line in new.splitlines() if line not in WITHOUT_MODE.splitlines()]
    assert len(changed) == 2 and all("_model: " in line for line in changed)
    assert "arrows_mode" not in yaml.safe_load(new)["inference"]


# ----- What is in doubt -----


def test_dials_without_a_calibration_are_named(cv2, ca):
    from tests.unit.test_calibrated_arrows import _dial
    from watermeter import arrow_calibration

    config = config_with(2)
    detector = ca.CalibratedArrowDetector.from_config(config)
    assert ca.dial_doubts(config, detector, "collecting") == DialDoubts(DIALS[:2], (), "collecting")

    dial = _dial(arrow_calibration)
    dial.roi = dict(ROI)
    detector = ca.CalibratedArrowDetector({"analog_1": dial}, ca.analog_rois_from_config(config))
    assert ca.dial_doubts(config, detector).uncalibrated == ("analog_2",)
    detector.set_rois({"analog_1": {**ROI, "x": 0.5}, "analog_2": ROI})
    assert ca.dial_doubts(config, detector).uncalibrated == DIALS[:2]


def test_other_modes_and_meters_without_dials_have_no_doubts(ca):
    from watermeter.opencv_arrows import OpenCVArrowDetector

    detector = ca.CalibratedArrowDetector({})
    for reader in (None, object(), OpenCVArrowDetector()):
        assert ca.dial_doubts(config_with(), reader) == DialDoubts()
    assert ca.dial_doubts(config_with(0), detector) == DialDoubts()
    assert ca.dial_doubts(config_with(process_separate=True), detector) == DialDoubts()


def test_missing_needle_is_noticed_and_changes_no_reading(cv2, ca):
    from watermeter.opencv_arrows import OpenCVArrowDetector

    config, detector = config_with(), ca.CalibratedArrowDetector({})
    red, black = (cv2.imencode(".png", image)[1].tobytes() for image in (render_dial(cv2, 3.3), without_needle(cv2)))
    for image, missing in ((red, ()), (black, ("analog_1",)), (red, ())):
        result = detector.predict_from_bytes(image, image_id="analog_1")
        assert result == OpenCVArrowDetector().predict_from_bytes(image)
        assert ca.dial_doubts(config, detector).no_needle == missing


@pytest.mark.parametrize("job,expected", [("idle", ""), ("done", ""), ("running", "running"), ("failed", "failed")])
def test_progress_of_the_calibration(tmp_path, job, expected):
    from watermeter.calibration_session import CalibrationSession

    session = CalibrationSession(tmp_path, get_config=lambda: {})
    session._state["job"]["state"] = job
    assert session.progress == expected
    session._state["collecting"] = True
    assert session.progress == "collecting"


# ----- Home -----


@pytest.mark.parametrize(
    "doubts,title,named",
    [
        (DialDoubts(DIALS), "Dials not calibrated yet.", "Calibrate the dials"),
        (DialDoubts(DIALS, (), "collecting"), "Dials not calibrated yet.", "being collected"),
        (DialDoubts(DIALS, (), "running"), "Dials not calibrated yet.", "is running"),
        (DialDoubts(DIALS, (), "failed"), "Dials not calibrated yet.", "failed"),
        (DialDoubts(("analog_2", "analog_4")), "Not calibrated: A2 and A4.", "Calibrate the dials"),
        (DialDoubts(DIALS, ("analog_1",)), "Needles not found.", "image of A1 has"),
        (DialDoubts(DIALS, outdated="moved"), "The camera was moved.", "Calibrate the dials again"),
        (DialDoubts(DIALS, (), "collecting", outdated="moved"), "The camera was moved.", "being collected"),
        (DialDoubts(DIALS, (), "running", outdated="moved"), "The camera was moved.", "is running"),
        (DialDoubts(DIALS, (), "failed", outdated="moved"), "The camera was moved.", "Calibrate the dials again"),
        (DialDoubts(DIALS, (), "collecting", outdated="question"), "Was the camera moved?", "Until you answer"),
        (DialDoubts(DIALS, outdated="shifted"), "The reference image has shifted.", "wrong by 0.1 m³ or more"),
        (DialDoubts(DIALS, outdated="settings"), "Rotation, lens or tilt were changed.", "Calibrate the dials again"),
        (DialDoubts(DIALS, outdated="changing"), "The calibration is not used.", "being checked"),
        (DialDoubts(DIALS, ("analog_1",), outdated="moved"), "Needles not found.", "image of A1 has"),
        (DialDoubts(misfit=LOW), "The calibration of A1 does not fit.", "A1 is read 0.27 lower than A2 demands."),
        (DialDoubts(misfit=LOW), "The calibration of A1 does not fit.", "wrong by 0.1 m³. Calibrate the dials again"),
        (DialDoubts(misfit=(("analog_2", 0.3),)), "The calibration of A2 does not fit.", "0.30 higher than A3"),
        (DialDoubts(misfit=(("analog_2", 0.3),)), "The calibration of A2 does not fit.", "wrong by 0.01 m³"),
        (DialDoubts(misfit=(*LOW, ("analog_2", 0.3))), "The calibration of A1 and A2 does not fit.", "by 0.1 m³"),
        (DialDoubts((), (), "collecting", LOW), "The calibration of A1 does not fit.", "being collected"),
        (DialDoubts((), (), "running", LOW), "The calibration of A1 does not fit.", "is running"),
        (DialDoubts((), (), "failed", LOW), "The calibration of A1 does not fit.", "failed"),
        (DialDoubts(("analog_3",), misfit=LOW), "Not calibrated: A3.", "Calibrate the dials"),
        (DialDoubts((), ("analog_1",), misfit=LOW), "Needles not found.", "image of A1 has"),
    ],
)
def test_note_names_the_doubt_and_changes_no_status(doubts, title, named):
    plain, noted = view(make_state()), view(make_state(), dial_doubts=doubts)
    assert plain.dials is None
    assert noted.dials.title == title and named in f"{noted.dials.text} {noted.dials.action}"
    assert plain.status == noted.status and noted.status.state == "accepted"


@pytest.fixture
def real_pages(test_client, monkeypatch):
    templates = Jinja2Templates(directory=str(ROOT / "watermeter" / "templates"))
    pages.register_template_globals(templates)
    monkeypatch.setattr(pages, "templates", templates)


@pytest.mark.usefixtures("real_pages")
def test_home_links_the_way_out(test_client, mock_service):
    for doubts, target in ((DialDoubts(DIALS), "/calibration"), (DialDoubts((), DIALS), "/roi-config")):
        mock_service.reading_view.return_value = view(make_state(), dial_doubts=doubts)
        page = test_client.get("/api/status/html").text
        note = page.split('aria-label="Dials"')[1]
        assert f'href="{target}"' in note and page.count('class="wm-status') == 1
    mock_service.reading_view.return_value = view(make_state())
    assert 'aria-label="Dials"' not in test_client.get("/api/status/html").text


# ----- Setup, Calibration and Training -----


@pytest.mark.usefixtures("real_pages")
@pytest.mark.parametrize("mode", ["calibrated", "model"])
def test_pages_lead_to_the_calibration_only_in_its_mode(test_client, mock_service, mode):
    mock_service.config = {"inference": {"arrows_mode": mode}}
    setup = test_client.get("/roi-config?setup=1").text
    assert ('id="setup-calibrate" hidden' in setup) is (mode == "model")
    assert '<p id="needle-hint" class="wm-muted" hidden>' in test_client.get("/training").text  # the script shows it


def test_roi_page_is_told_that_the_needle_is_missing(cv2, ca, test_client, monkeypatch):
    from watermeter.routes import roi

    service = MagicMock()
    monkeypatch.setattr(roi, "get_inference_service", lambda: service)

    async def recognize(*_args):
        return {"class": "3.3", "confidence": 0.9}

    monkeypatch.setattr(roi, "recognize_image", recognize)
    everything = {"x": 0, "y": 0, "width": 1, "height": 1}
    for reader, image, expected in (
        (ca.CalibratedArrowDetector({}), render_dial(cv2, 3.3), False),
        (ca.CalibratedArrowDetector({}), without_needle(cv2), True),
        (object(), without_needle(cv2), None),
    ):
        service.get_classifier.return_value = reader
        monkeypatch.setattr(roi, "_load_corrected_reference", lambda _view, image=image: (image, *image.shape[:2]))
        answer = test_client.post("/api/roi/analog-preview", json=everything).json()
        assert answer.get("no_needle") is expected and base64.b64decode(answer["image_base64"])
