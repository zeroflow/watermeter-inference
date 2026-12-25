"""Rail, Account page (theme, logout) and theme include: entries, current page, the auth shim on every page."""

import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader

from watermeter.routes.pages import register_template_globals

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "watermeter" / "templates"
PAGES = [
    "dashboard",
    "label",
    "training",
    "roi_config",
    "config_editor",
    "explore",
    "calibration",
    "setup",
    "login",
    "account",
]


@pytest.fixture(scope="module")
def templates():
    """The real templates (the shared test_client fixture stubs the pages ones)."""
    tmpl = Jinja2Templates(directory=str(TEMPLATES_DIR))
    register_template_globals(tmpl)
    return tmpl


class NavLinks(HTMLParser):
    """The links of the rail: target, attributes and visible text."""

    def __init__(self, html: str):
        super().__init__()
        self.links: list[dict] = []
        self.tags: list[str] = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "a":
            self.links.append({**dict(attrs), "text": ""})

    def handle_data(self, data):
        if self.links:
            self.links[-1]["text"] += data.strip()


def rail(active: str, mode: str = "model") -> NavLinks:
    env = Environment(loader=FileSystemLoader(TEMPLATES_DIR))
    env.globals["arrows_mode"] = lambda: mode
    return NavLinks(env.get_template("_nav.html").render(nav_active=active))


ENTRIES = {
    "dashboard": ("/", "Home"),
    "label": ("/label", "Label"),
    "training": ("/training", "Training"),
    "roi": ("/roi-config", "ROI"),
    "calibration": ("/calibration", "Calib"),
    "config": ("/config-editor", "Config"),
    "account": ("/account", "Account"),
}


@pytest.mark.parametrize("mode", ["model", "calibrated"])
def test_rail_holds_the_pages_and_nothing_else(mode):
    """Theme and logout are on the Account page (D15). Every entry has a visible name."""
    nav = rail("", mode)
    expected = [entry for key, entry in ENTRIES.items() if key != "calibration" or mode == "calibrated"]
    assert [(link["href"], link["text"]) for link in nav.links] == expected
    assert not {"button", "form", "script", "style"} & set(nav.tags)


@pytest.mark.parametrize("active", ENTRIES)
def test_rail_marks_the_current_page(active):
    current = [link["href"] for link in rail(active, "calibrated").links if link.get("aria-current") == "page"]
    assert current == [ENTRIES[active][0]]


@pytest.mark.parametrize("page", [page for page in PAGES if page not in ("login", "setup")])
def test_every_page_behind_the_login_has_the_rail(page):
    """The rail leads to Account, so logout is one action away from every page."""
    assert "{% include '_nav.html' %}" in (TEMPLATES_DIR / f"{page}.html").read_text(encoding="utf-8")


def test_account_offers_theme_and_a_post_logout(templates):
    """Logout is a plain POST form that works without JavaScript; the theme needs it and stays hidden without."""
    html = templates.get_template("account.html").render(nav_active="account")
    assert re.search(r'<form method="post" action="/logout"[^>]*>\s*<button type="submit"', html)
    assert 'href="/logout"' not in html
    assert re.search(r'<section [^>]*id="theme-section"[^>]* hidden>', html)
    assert re.findall(r'<input type="radio" name="theme" value="(\w+)">', html) == ["auto", "light", "dark"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_theme_choice_behaviour(templates):
    """A theme stored before the update still applies, and the Account page shows and changes it."""
    theme = re.search(r"<script>(.*?)</script>", templates.get_template("_theme.html").render(), re.S)[1]
    result = subprocess.run(
        ["node", "tests/unit/js/theme_check.js", "watermeter/static/account.js"],
        cwd=TEMPLATES_DIR.parents[1],
        input=theme,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "theme: all checks passed" in result.stdout


def test_theme_include_loads_the_auth_shim(templates):
    """_theme.html loads /static/auth.js."""
    assert 'src="/static/auth.js?v=' in templates.get_template("_theme.html").render()


@pytest.mark.parametrize("page", PAGES)
def test_every_page_includes_the_theme_partial(page):
    """Each page template pulls in _theme.html, which is how the shim reaches every page."""
    source = (TEMPLATES_DIR / f"{page}.html").read_text(encoding="utf-8")
    assert "{% include '_theme.html' %}" in source


def test_theme_include_has_an_icon_link(templates):
    """Without an icon link the browser asks for /favicon.ico, which the app does not serve."""
    assert '<link rel="icon" ' in templates.get_template("_theme.html").render()
