"""What the pages are told about a moved camera, and the answer of the owner."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

from tests.unit.test_archive_labels import Meter
from tests.unit.test_camera_position import DARK, REFERENCE, moved_by, turned
from tests.unit.test_moved_camera import collect, files, session_of
from watermeter import calibrated_arrows
from watermeter.camera_position import FIRST, get_camera_position
from watermeter.routes import roi
from watermeter.routes.pages import register_template_globals
from watermeter.watermeter_service import WatermeterService

ROOT = Path(__file__).resolve().parents[2]
URL = "/api/camera-position"


class Page:
    """Takes reference images through the route of the ROI page."""

    def __init__(self, client, meter, monkeypatch):
        self.client, self.meter, self.monkeypatch = client, meter, monkeypatch
        self.session = meter.service.calibration_session
        assert self.take(REFERENCE).status_code == 200

    def take(self, image, route="fetch-image"):
        class Answer:
            content, headers = image, {"content-type": "image/jpeg"}

        async def fetch(url, timeout):
            return Answer()

        self.monkeypatch.setattr(roi, "fetch", fetch)
        body = {"json": {"url": "http://cam.example/a.jpg"}} if route == "image-source" else {}
        return self.client.post(f"/api/roi/{route}", **body)

    def camera(self):
        return self.client.get(URL).json()["camera"]

    def answer(self, moved, view=None):
        return self.client.post(f"{URL}/answer", json={"moved": moved, "view": view or self.camera()["view"]})

    def status(self):
        return self.client.get("/api/calibration/status").json()


@pytest.fixture
def page(test_client, mock_service, tmp_path, monkeypatch):
    monkeypatch.setattr(calibrated_arrows, "CALIBRATION_DIR", tmp_path)
    monkeypatch.setattr(roi, "REFERENCE_PATH", tmp_path / "data" / "reference_raw.jpg")
    meter = Meter(tmp_path)
    meter.config["inference"]["arrows_mode"] = "calibrated"
    meter.config["images"] = {"src": "http://cam.example/a.jpg"}
    mock_service.config = meter.config
    mock_service.calibration_session = session_of(meter)
    mock_service.views_in_use = lambda: WatermeterService.views_in_use(mock_service)
    meter.service = mock_service
    return Page(test_client, meter, monkeypatch)


@pytest.mark.parametrize("route", ["fetch-image", "image-source"])
def test_moved_camera_is_named(page, route):
    collect(page.session)
    page.take(turned(137), route)
    camera = page.camera()
    assert (camera["state"], camera["title"]) == ("moved", "The camera was moved.")
    assert camera["text"] == (
        "The calibration and 25 collected images belong to the earlier position and are not used. "
        "Check the boxes of the dials, then collect new images."
    )
    status = page.status()
    assert status["camera"] == camera and status["calibration"]["outdated"] == "moved"
    assert all(dial["stale"] for dial in status["calibration"]["dials"].values())
    assert not status["session"]["collecting"] and not status["session"]["frames_usable"] and files(page.session) == 25
    page.client.post("/api/calibration/collect/start", json={"type": "frames", "value": 50})
    assert files(page.session) == 0
    assert page.camera()["text"] == (
        "The calibration belongs to the earlier position and is not used. Images for a new one are being collected."
    )


def test_unmoved_camera_is_not_mentioned(page):
    collect(page.session)
    page.take(moved_by(0.1))
    assert page.camera()["state"] == "ok" and page.status()["calibration"]["outdated"] == ""
    assert page.session.status()["collecting"]


@pytest.mark.parametrize("image, why", [(moved_by(0.6), "is shifted"), (DARK, "could not be compared")])
def test_question_and_no(page, image, why):
    collect(page.session)
    page.take(image)
    camera = page.camera()
    assert camera["state"] == "question" and why in camera["text"]
    answer = page.answer(False)
    assert answer.status_code == 200 and answer.json()["camera"]["state"] == "shifted"
    page.session.stop()
    assert "then calibrate again. The collected images can be used." in page.camera()["text"]
    assert page.client.post("/api/calibration/run").status_code == 200


def test_question_and_yes(page):
    collect(page.session)
    page.take(moved_by(0.6))
    assert page.client.post("/api/calibration/run").status_code == 409
    assert page.answer(True).json()["camera"]["state"] == "moved"
    assert not page.session.status()["collecting"] and files(page.session) == 25
    assert page.client.post("/api/calibration/run").status_code == 400


def test_answer_to_an_old_question(page):
    page.take(moved_by(0.6))
    old = page.camera()["view"]
    page.take(moved_by(1.4))
    answer = page.answer(False, old)
    assert answer.status_code == 409 and answer.json()["camera"]["state"] == "question"
    assert page.camera()["view"] != old


def test_answer_cannot_be_saved(page, monkeypatch):
    page.take(moved_by(0.6))

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("watermeter.camera_position.write_json", full)
    answer = page.answer(False)
    assert answer.status_code == 500 and answer.json()["message"] == "No space left on device"
    assert page.camera()["state"] == "question"
    failed = page.take(turned(137))
    assert failed.status_code == 500 and "existing reference image was kept" in failed.json()["message"]
    assert get_camera_position().reference_path.read_bytes() != turned(137)


def test_changed_rotation_is_named(page):
    collect(page.session).run()
    doc = json.loads((page.meter.root / "cal.json").read_text())
    assert doc["picture"]["view"] == FIRST and page.camera()["state"] == "ok"
    page.meter.config["detection"]["rotation"] = 0.5
    assert page.camera()["title"] == "Rotation, lens or tilt were changed."
    page.meter.config["detection"]["rotation"] = 0
    assert page.camera()["state"] == "ok"


def test_other_modes(page):
    page.meter.config["inference"]["arrows_mode"] = "model"
    page.take(moved_by(0.6))
    assert page.camera()["state"] == "question"  # the archive can still be labelled by the calibration
    page.answer(True)
    assert page.camera()["state"] == "ok"
    page.meter.config["inference"]["arrows_mode"] = "calibrated"
    page.meter.config["images"]["process_separate"] = True
    assert page.camera()["state"] == "ok"


def test_both_routes_need_a_login(anon_client_configured):
    assert anon_client_configured.get(URL).status_code == 401
    assert anon_client_configured.post(f"{URL}/answer", json={"moved": True, "view": "x"}).status_code in (401, 403)


@pytest.mark.parametrize("name, link", [("roi_config", True), ("calibration", False)])
def test_block_on_both_pages(name, link):
    templates = Jinja2Templates(directory=str(ROOT / "watermeter" / "templates"))
    register_template_globals(templates)
    html = templates.get_template(f"{name}.html").render(nav_active="", mode_active=True, setup_mode=False)
    script = (ROOT / "watermeter" / "static" / "camera-position.js").read_text()
    used = set(re.findall(r"\$\('([\w-]+)'\)", script))
    assert len(used) > 6 and used - set(re.findall(r'\bid="([^"]+)"', html)) == (set() if link else {"camera-link"})
    page_script = "roi-config.js" if link else "calibration.js"
    assert html.index("/static/camera-position.js") < html.index(f"/static/{page_script}")
    assert "innerHTML" not in script


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_scripts():
    result = subprocess.run(
        ["node", "tests/unit/js/camera_position_check.js"], cwd=ROOT, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "camera position: all checks passed" in result.stdout
