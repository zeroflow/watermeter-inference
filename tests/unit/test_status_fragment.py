"""Home as HTML: dashboard.html and status_fragment.html print the view of reading_view.py and decide nothing."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

import watermeter.routes.pages as pages_module
from tests.unit.test_reading_view import BAD, CONFIG, GOOD, MISMATCH, PENDING, TABLE, make_state, rejected, view
from watermeter import config_utils
from watermeter.health import FAILURE_TEXTS

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "watermeter" / "templates"
VOID = {"img", "br", "wbr", "input", "meta", "link", "path", "circle"}


class Node:
    def __init__(self, tag="", attrs=(), parent=None):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    @property
    def text(self) -> str:
        return " ".join("".join(c if isinstance(c, str) else c.raw() for c in self.children).split())

    def raw(self) -> str:
        return "".join(c if isinstance(c, str) else c.raw() for c in self.children)

    def all(self, name: str = "", **attrs) -> list["Node"]:
        """Descendants with this class and these attributes."""
        found = []
        for child in self.children:
            if isinstance(child, Node):
                wanted = {k.replace("_", "-"): v for k, v in attrs.items()}
                if (not name or name in child.classes) and wanted.items() <= {"tag": child.tag, **child.attrs}.items():
                    found.append(child)
                found += child.all(name, **attrs)
        return found


class Tree(HTMLParser):
    def __init__(self, html: str):
        super().__init__()
        self.root = self.at = Node()
        self.feed(html)
        assert self.at is self.root, f"<{self.at.tag}> is not closed"

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.at)
        self.at.children.append(node)
        if tag not in VOID:
            self.at = node

    def handle_endtag(self, tag):
        if tag not in VOID:
            assert self.at.tag == tag, f"</{tag}> closes <{self.at.tag}>"
            self.at = self.at.parent

    def handle_data(self, data):
        self.at.children.append(data)


@pytest.fixture
def templates():
    tmpl = Jinja2Templates(directory=str(TEMPLATES_DIR))
    pages_module.register_template_globals(tmpl)
    return tmpl


@pytest.fixture
def show(templates):
    """Renders the fragment for the arguments of ``view`` in test_reading_view.py."""

    def render(*args, **kwargs) -> Node:
        html = templates.get_template("status_fragment.html").render(view=view(*args, **kwargs))
        assert "<script" not in html and not re.search(r"\son\w+=|\sstyle=", html), "the CSP is meant to forbid these"
        return Tree(html).root

    return render


def prediction(position, value, model="digits", confidence=0.99, **more):
    return {
        "id": position,
        "class": value,
        "model": model,
        "confidence": confidence,
        "image_base64": f"IMG{position}",
        **more,
    }


ALL = [prediction(f"digit_{i}", str(i)) for i in (1, 2, 3)]
ALL += [prediction(f"analog_{i}", f"{i}.4", "arrows") for i in (1, 2, 3, 4)]


# --- Status ---


@pytest.mark.parametrize("name", TABLE)
def test_exactly_one_status_with_the_texts_of_the_view(show, name):
    """Title, text and action are printed in every state, also when an accepted reading has a note."""
    arguments, state, title, position, _ = TABLE[name]
    root, expected = show(**arguments), view(**arguments).status
    (status,) = root.all("wm-status")
    assert status.attrs["data-state"] == state and status.attrs["data-key"] == expected.key
    assert status.all(tag="b")[0].text == " ".join(title.split())
    for text in (expected.text, expected.action, *(t for i in expected.more for t in (i.title, i.text, i.action))):
        assert " ".join(text.split()) in status.text
    assert [item.text for folded in status.all(tag="details") for item in folded.all(tag="li")] == list(expected.details)
    assert len(status.all(tag="li")) == len(expected.more) + len(expected.details)
    buttons = status.all("wm-btn")
    assert [b.text for b in buttons] == ([expected.button.label] if expected.button else [])
    assert [("primary" in b.classes) for b in buttons] == ([expected.button.main] if expected.button else [])
    assert len(root.all("check")) == (state == "check") + (position is not None)
    assert not root.all(role="status"), "each refresh would announce it again"


def test_an_accepted_status_looks_neutral(show):
    (status,) = show(make_state()).all("wm-status")
    assert status.classes == ["wm-status", "accepted"]


def test_fault_names_its_reason_and_links_to_the_camera_setting(show):
    assert not show(make_state(), health=BAD).all(tag="a")
    refused = BAD.__class__(**{**BAD.as_dict(), "reason": "camera_address_refused"})
    (status,) = show(make_state(), health=refused).all("wm-status")
    assert status.attrs["data-reason"] == "camera_address_refused"
    assert [link.attrs["href"] for link in status.all(tag="a")] == ["/roi-config?setup=1"]


def test_way_to_the_config_page_is_a_link(show):
    """Only where the value is not entered on Home."""
    (link,) = show(make_state([MISMATCH], status="warning")).all("wm-status")[0].all(tag="a")
    assert (link.text, link.attrs["href"]) == ("Config page", "/config-editor#correct-title")
    assert not show(rejected()).all("wm-status")[0].all(tag="a")


def test_foreign_text_is_escaped(templates):
    evil = '"><script>alert(1)</script>'
    state = make_state(["<b>odd</b>"], predictions=[prediction("digit_1", evil)])
    config = {**CONFIG, "homeassistant": {"device": {"name": evil}}}
    shown = view(state, config=config)
    html = templates.get_template("status_fragment.html").render(view=shown)
    page = templates.get_template("dashboard.html").render(name=shown.name, models_loaded=True, refresh_seconds=5)
    assert "&lt;b&gt;odd" in html
    assert "<script>alert" not in html + page
    assert "&lt;script&gt;alert" in html and "&lt;script&gt;alert" in page


# --- Register ---


def test_register_is_one_value_for_screen_readers(show):
    root = show(make_state(predictions=ALL))
    (drums,) = root.all(role="img")
    assert drums.attrs["aria-label"] == "12.3000 m³"
    assert [d.text for d in drums.all("drum")] == list("0123000")
    assert [("dec" in c.classes, "lead" in c.classes, "unit" in c.classes) for c in drums.all("col")] == (
        [(False, True, False), (False, False, False), (False, False, True)] + [(True, False, False)] * 4
    )
    assert not drums.all(tag="button"), "controls inside an image cannot be reached"


def test_zero_is_a_reading(show):
    root = show(make_state(), value=0.0)
    assert [d.text for d in root.all("drum")] == list("0000000")
    assert root.all(role="img")[0].attrs["aria-label"] == "0.0000 m³"


def test_no_value_shows_no_digits(show):
    root = show(make_state(status="idle"), value=None)
    assert {d.text for d in root.all("drum")} == {"–"}
    assert root.all(role="img")[0].attrs["aria-label"] == "No value yet"


def test_rejected_reading_does_not_replace_the_value(show):
    root = show(rejected(predictions=ALL))
    assert root.all(role="img")[0].attrs["aria-label"] == "12.3000 m³"
    assert "12.2000" in root.all("wm-status")[0].text
    (button,) = root.all(id="enter-value")
    assert (button.attrs["data-suggested"], button.attrs["data-from"]) == ("12.2000", "reading")


@pytest.mark.parametrize("digits, dials", [(d, a) for d in range(1, 7) for a in range(7)])
def test_any_number_of_positions(show, digits, dials):
    config = {**CONFIG, "detection": {"digits": {"count": digits}, "analogs": {"count": dials}}}
    root = show(make_state(), value=1.0, config=config)
    rollers, evidence = root.all("drums")[0].all("col"), root.all("evidence")[0].all("col")
    assert len(rollers) == len(evidence) == digits + dials
    assert [("unit" in c.classes) for c in rollers] == [("unit" in c.classes) for c in evidence]
    assert sum("unit" in c.classes for c in rollers) == 1
    assert ("dense" in root.all("wm-reg")[0].classes) == (digits + dials > 7)


# --- Evidence ---


def test_evidence_below_each_roller(show):
    crops = show(make_state(predictions=ALL)).all("crop")
    assert [c.tag for c in crops] == ["button"] * 7
    first, dial = crops[0], crops[3]
    assert first.all(tag="img")[0].attrs == {"src": "data:image/jpeg;base64,IMGdigit_1", "alt": ""}
    assert (dial.all("raw")[0].text, dial.all("place")[0].text) == ("1.4", "A10.1")
    assert dial.attrs["aria-label"] == "A1, place value 0.1, read as 1.4. Enlarge the image"
    data = {k: v for k, v in dial.attrs.items() if k.startswith("data-")}
    assert data == {
        "data-position": "analog_1",
        "data-label": "A1",
        "data-model": "arrows",
        "data-place": "0.1",
        "data-raw": "1.4",
        "data-confidence": "",
        "data-helper": "IMGanalog_2",
    }
    assert crops[-1].attrs["data-helper"] == first.attrs["data-helper"] == ""


def test_confidence_only_when_it_is_low(show):
    low = prediction("digit_2", "1", confidence=0.41)
    root = show(make_state(predictions=[ALL[0], low, *ALL[2:]]))
    assert [c.text for c in root.all("sure")] == ["41.0 %"]
    assert "confidence 41.0 %" in root.all("crop")[1].attrs["aria-label"]


def test_marked_position(show):
    root = show(make_state([MISMATCH], predictions=ALL))
    assert [c.classes for c in root.all("evidence")[0].all("check")] == [["col", "arrows", "check"]]


def test_no_image_yet(show):
    root = show(make_state(status="idle"))
    assert [c.text for c in root.all("none")] == ["No image yet"] * 7
    assert not root.all("crop")


# --- Time and age ---


def test_time_with_zone_and_age(show):
    (line,) = show(make_state()).all(id="reading-time")
    assert line.attrs["hx-swap-oob"] == "true"
    (time,) = line.all(tag="time")
    assert time.attrs["datetime"] == GOOD.last_good_reading and "T" not in time.text and "." not in time.text
    assert line.text == "12.3000 m³. Accepted 2026-01-05 12:00:00 +00:00, 1 min ago."


def test_time_of_a_value_that_does_not_count_yet(show):
    root = show(make_state(status="pending_confirmation"), confirmation=PENDING)
    assert "Last accepted reading 2026-01-05" in root.all(id="reading-time")[0].text


def test_no_accepted_reading(show):
    unknown = GOOD.__class__(**{**GOOD.as_dict(), "last_good_reading": None, "age_seconds": None})
    assert show(make_state(), value=None, health=unknown).all(id="reading-time")[0].text == "No accepted reading yet."


# --- Page ---


@pytest.mark.parametrize("seconds", [2, 5, 60])
def test_page_refreshes_at_the_interval(templates, seconds):
    html = templates.get_template("dashboard.html").render(name="x", models_loaded=True, refresh_seconds=seconds)
    assert f'hx-trigger="load, every {seconds}s, refresh"' in html
    assert "<h1>x</h1>" in html and "<title>x</title>" in html
    assert 'type="checkbox"' not in html


def test_page_has_no_inline_handlers_or_styles():
    source = (TEMPLATES_DIR / "dashboard.html").read_text()
    assert not re.search(r"\son\w+=|\sstyle=|<style", source)


def test_read_now_needs_models(templates):
    render = templates.get_template("dashboard.html").render
    button = re.compile(r'<button[^>]*id="read-now"[^>]*>')
    on, off = (button.search(render(name="x", refresh_seconds=5, models_loaded=m)).group() for m in (True, False))
    assert "disabled" not in on.replace("hx-disabled-elt", "") and " disabled" in off


@pytest.mark.parametrize(
    "dashboard, expected",
    [
        (None, 5),
        ({}, 5),
        ("text", 5),
        ({"auto_refresh_interval": None}, 5),
        *(({"auto_refresh_interval": v}, v) for v in (2, 5, 30, 60)),
        *(({"auto_refresh_interval": v}, 5) for v in (-1, 0, 1, 61, 3600, 7.5, "10", "abc", True, [10])),
    ],
)
def test_refresh_interval(dashboard, expected):
    """Absent, valid, too small, too large and not a whole number."""
    assert config_utils.refresh_interval({"dashboard": dashboard}) == expected
    assert config_utils.refresh_interval({}) == 5


def test_page_has_one_main_action(templates):
    render = templates.get_template("dashboard.html").render
    button = re.compile(r'<button[^>]*id="read-now"[^>]*>')
    for other in (False, True):
        html = render(name="x", refresh_seconds=5, models_loaded=True, other_action=other)
        assert ("primary" in button.search(html).group()) is not other


def test_dialog_for_the_value_is_outside_the_refreshed_part(templates):
    page = Tree(templates.get_template("dashboard.html").render(name="x", refresh_seconds=5, models_loaded=True)).root
    assert page.all(id="value-dialog") and not page.all(id="reading")[0].all(id="value-dialog")
    (field,) = page.all(id="value-input")
    assert field.attrs["inputmode"] == "decimal" and page.all(tag="label", **{"for": "value-input"})


def test_routes_print_the_view(test_client, mock_service, templates, monkeypatch):
    monkeypatch.setattr(pages_module, "templates", templates)
    monkeypatch.setattr(pages_module, "Path", lambda path: TEMPLATES_DIR)  # the reference image exists
    mock_service.reading_view.return_value = view(make_state())
    mock_service.config["dashboard"] = {"auto_refresh_interval": 30}
    html = test_client.get("/").text
    assert "<h1>Garden meter</h1>" in html and "every 30s" in html
    assert 'data-state="accepted"' in test_client.get("/api/status/html").text


def test_note_about_the_boxes_leads_to_the_roi_page(show):
    region = {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}
    detection = {"digits": {"count": 3, "rois": [region]}, "regions_to_check": ["digits"]}
    html = show(make_state(), config={**CONFIG, "detection": detection})
    (note,) = [n for n in html.all("start-models") if "The boxes may not fit the image." in n.text]
    assert note.all(tag="a")[0].attrs["href"] == "/roi-config"


@pytest.fixture
def config_file(test_client, tmp_path):
    return tmp_path / "config.yaml"


@pytest.mark.parametrize(
    "before", ["", "dashboard:\n", "dashboard:\n  port: 8001  # keep\n  auto_refresh_interval: 5\n"]
)
def test_saving_the_interval(test_client, mock_service, config_file, before):
    config_file.write_text(config_file.read_text() + before)
    response = test_client.post("/api/config/refresh-interval", json={"seconds": 15})
    assert (response.status_code, response.json()) == (200, {"success": True, "seconds": 15})
    saved = config_file.read_text()
    assert config_utils.load_config(config_file)["dashboard"]["auto_refresh_interval"] == 15
    assert ("# keep" in saved) == ("# keep" in before)
    (applied,) = mock_service.reload_config.call_args.args
    assert config_utils.refresh_interval(applied) == 15


@pytest.mark.parametrize("seconds", [1, 61, 7.5, "10", "", None, True, [5]])
def test_unusable_interval_is_not_saved(test_client, mock_service, config_file, seconds):
    before = config_file.read_text()
    response = test_client.post("/api/config/refresh-interval", json={"seconds": seconds})
    assert response.status_code == 400 and response.json()["success"] is False
    assert config_file.read_text() == before and not mock_service.reload_config.called


def test_web_ui_contains_no_german_text():
    """The web UI is English only (BL-55)."""
    german = re.compile(
        r"[äöüßÄÖÜ]|\b(nicht|Fehler|letzte[rs]?|noch|kein[e]?|Messung|aktiviert|deaktiviert|gültig\w*|Sekunden|und|oder|wird"
        r"|Bitte|Speichern|Abbrechen|Einstellungen|Zurück|Weiter)\b",
        re.IGNORECASE,
    )
    files = [*TEMPLATES_DIR.glob("*.html"), *(TEMPLATES_DIR.parent / "static").glob("*.js")]
    assert len(files) > 20
    hits = [f"{f.name}: {line.strip()}" for f in files for line in f.read_text().splitlines() if german.search(line)]
    hits += [text for texts in FAILURE_TEXTS.values() for text in texts if german.search(text)]
    assert hits == []
