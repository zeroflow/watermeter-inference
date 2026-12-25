"""Shared look of the web UI: fonts, icons, versioned assets, no emoji, contrast, number and time scripts."""

import hashlib
import html
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.templating import Jinja2Templates

from watermeter.build_info import build_id
from watermeter.routes.pages import register_template_globals

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "watermeter" / "static"
TEMPLATES = ROOT / "watermeter" / "templates"
FONTS = STATIC / "fonts"
STYLESHEETS = sorted(STATIC.glob("*.css"))
VERSIONED_NAME = re.compile(r"-\d+\.\d+\.\d+[.-][\w.-]+$")


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def css_urls(path: Path) -> list[str]:
    return re.findall(r"url\(\s*[\"']?([^\"')]+)", without_comments(path.read_text()))


def rendered_theme() -> str:
    tmpl = Jinja2Templates(directory=str(TEMPLATES))
    register_template_globals(tmpl)
    return tmpl.get_template("_theme.html").render()


# --- Fonts (D3) ---


def test_every_font_of_the_stylesheets_exists_and_none_is_left_over():
    used = {url for css in STYLESHEETS for url in css_urls(css)}
    assert used == {f"fonts/{path.name}" for path in FONTS.glob("*.woff2")}
    assert len(used) == 4


def test_fonts_match_their_checksums_and_have_a_licence():
    rows = re.findall(r"^\| `([^`]+)` .*\(`([^`]+)`\) \| `([0-9a-f]{64})` \|$", (FONTS / "README.md").read_text(), re.M)
    assert {name for name, _, _ in rows} == {path.name for path in FONTS.glob("*.woff2")}
    for name, licence, checksum in rows:
        assert hashlib.sha256((FONTS / name).read_bytes()).hexdigest() == checksum, name
        assert "SIL OPEN FONT LICENSE Version 1.1" in (FONTS / licence).read_text()


@pytest.mark.parametrize("client", ["anon_client", "anon_client_configured"])
def test_look_is_served_without_login(client, request):
    """/setup and /login need the same fonts, styles and scripts as the pages behind the login."""
    client = request.getfixturevalue(client)
    urls = re.findall(r"(?:href|src)=\"(/static/[^\"]+)\"", rendered_theme())
    urls += [f"/static/{url}" for css in STYLESHEETS for url in css_urls(css)]
    assert len(urls) > 10
    for url in urls:
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 200, url
        if ".woff2" in url:
            assert response.content[:4] == b"wOF2"


def test_preloaded_fonts_are_the_ones_of_the_stylesheet():
    """Another URL for the same file would load it twice."""
    preloaded = re.findall(r"rel=\"preload\" href=\"([^\"]+)\"", rendered_theme())
    assert preloaded and set(preloaded) <= {f"/static/{url}" for url in css_urls(STATIC / "zaehlwerk.css")}


# --- Assets of the pages (D2) ---


@pytest.mark.parametrize("template", sorted(TEMPLATES.glob("*.html")), ids=lambda path: path.name)
def test_assets_are_local_and_versioned(template):
    """After an update a page must not combine new HTML with cached files of the previous version."""
    tags = re.findall(r"<(?:script|link)\b[^>]*>", template.read_text())
    for tag in tags:
        found = re.search(r"\b(?:src|href)=([\"'])(.*?)\1", tag)
        assert found, f"{tag}: the policy refuses inline scripts"
        url = found.group(2)
        assert url.startswith("/static/"), tag
        path, _, query = url.removeprefix("/static/").partition("?")
        assert (STATIC / path).is_file(), tag
        assert query == "v={{ build_id() }}" or (not query and VERSIONED_NAME.search(path)), tag


def test_theme_is_set_before_the_first_paint():
    """The script blocks the parser and stands before the styles, so that the wrong theme never flashes."""
    theme = rendered_theme()
    script = re.search(r'<script src="/static/theme\.js[^>]*>', theme)
    assert script and not re.search(r"\b(?:defer|async|type)\b", script[0])
    assert script.start() < theme.index('rel="stylesheet"')


def test_shared_assets_are_loaded_by_the_theme_partial_only():
    theme = rendered_theme()
    for name in ("zaehlwerk.css", "pages.css", "favicon.svg", "theme.js", "time.js", "number.js"):
        assert f'"/static/{name}?v={build_id()}"' in theme, name
        users = [path.name for path in TEMPLATES.glob("*.html") if f"/static/{name}" in path.read_text()]
        assert users == ["_theme.html"], name


@pytest.mark.parametrize("path", STYLESHEETS + sorted(TEMPLATES.glob("*.html")), ids=lambda path: path.name)
def test_styles_load_nothing_foreign(path):
    text = without_comments(path.read_text())
    assert "@import" not in text
    assert [url for url in css_urls(path) if re.match(r"(https?:)?//|data:", url)] == []


# --- Icons and emoji ---


def icon_paths() -> dict[str, str]:
    return dict(re.findall(r"^    '([\w-]+)': '(<.*>)',$", (TEMPLATES / "_icons.html").read_text(), re.M))


def test_icons_are_the_published_ones():
    """The published file is rebuilt from the macro's paths and compared with the listed checksum."""
    listed = dict(re.findall(r"^    ([\w-]+) ([0-9a-f]{64})\b", (TEMPLATES / "_icons.html").read_text(), re.M))
    icons = icon_paths()
    assert set(icons) == set(listed) != set()
    for name, elements in icons.items():
        published = (
            f'<!-- @license lucide-static v1.96.0 - ISC -->\n<svg\n  class="lucide lucide-{name}"\n'
            '  xmlns="http://www.w3.org/2000/svg"\n  width="24"\n  height="24"\n  viewBox="0 0 24 24"\n  fill="none"\n'
            '  stroke="currentColor"\n  stroke-width="2"\n  stroke-linecap="round"\n  stroke-linejoin="round"\n>\n'
            + "".join(f"  {element}\n" for element in re.findall(r"<[^>]+>", elements))
            + "</svg>\n"
        )
        assert hashlib.sha256(published.encode()).hexdigest() == listed[name], name
    assert "Lucide Icons and Contributors" in (STATIC / "vendor/lucide-LICENSE.txt").read_text()


def test_used_icons_exist_and_no_other_is_listed():
    used = {
        name
        for path in TEMPLATES.glob("*.html")
        if path.name != "_icons.html"
        for name in re.findall(r"icons\.icon\('([^']+)'\)", path.read_text())
    }
    assert used == set(icon_paths())


# Characters that browsers may draw as emoji. U+2713, a plain check mark, is none.
EMOJI = re.compile(
    "[\u203c\u2049\u20e3\u2122\u2139\u2194-\u2199\u21a9\u21aa\u231a-\u23ff\u25aa\u25ab\u25b6\u25c0\u25fb-\u25fe"
    "\u2600-\u2712\u2714-\u27bf\u2934\u2935\u2b00-\u2bff\ufe0f\U0001f000-\U0001faff]"
)


def decoded(text: str) -> str:
    """The text with HTML entities and the escapes of JavaScript and CSS resolved."""
    text = re.sub(r"\\u\{([0-9a-fA-F]+)\}", lambda m: chr(int(m[1], 16)), html.unescape(text))
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), text)
    text = re.sub(r"\\([0-9a-fA-F]{4,5})", lambda m: chr(int(m[1], 16)), text)
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


@pytest.mark.parametrize(
    "text", ["\U0001f50d", "\u26a0\ufe0f", "&#128065;", r"\uD83D\uDE48", r"\u{1F600}", r"\u274c", r"\26a0", "&#9654;"]
)
def test_emoji_scan_finds_every_notation(text):
    assert EMOJI.search(decoded(text))


SCANNED = [
    p for p in sorted([*TEMPLATES.rglob("*"), *STATIC.rglob("*")]) if p.suffix in {".html", ".js", ".css", ".svg"}
]


@pytest.mark.parametrize("path", [p for p in SCANNED if p.parent.name != "vendor"], ids=lambda path: path.name)
def test_no_emoji(path):
    lines = path.read_text().splitlines()
    assert [(number, line.strip()) for number, line in enumerate(lines, 1) if EMOJI.search(decoded(line))] == []


MARKUP = [path for path in SCANNED if path.suffix in {".html", ".js"} and path.parent.name != "vendor"]


@pytest.mark.parametrize("path", MARKUP, ids=lambda path: path.name)
def test_styles_are_only_in_stylesheets(path):
    """Scripts may set a single computed property, such as the width of a bar."""
    assert not re.search(r"<style|\sstyle\s*=\s*[\"']|cssText|setAttribute\(\s*[\"']style", path.read_text())


@pytest.mark.parametrize("path", MARKUP, ids=lambda path: path.name)
def test_no_inline_event_handlers(path):
    assert not re.search(r"<[^>]*\son[a-z]+\s*=\s*[\"']|hx-on|javascript:|\(\s*[\"']on[a-z]+[\"']\s*,", path.read_text())


def test_there_are_two_stylesheets_and_nothing_refers_to_the_old_one():
    assert [path.name for path in STYLESHEETS] == ["pages.css", "zaehlwerk.css"]
    sources = [path for name in ("watermeter", "scripts") for path in (ROOT / name).rglob("*")]
    sources += [ROOT / "README.md", ROOT / "DOCKER.md", ROOT / "Dockerfile"]
    text = {".css", ".html", ".js", ".md", ".py", ".sh", ""}
    users = [path.name for path in sources if path.is_file() and path.suffix in text and "style.css" in path.read_text()]
    assert users == []


@pytest.mark.parametrize("path", STYLESHEETS, ids=lambda path: path.name)
def test_every_rule_and_variable_has_a_user(path):
    """Classes and ids of the rules appear in a template or script, and every variable in use is defined."""
    css = without_comments(path.read_text())
    markup = "\n".join(source.read_text() for source in MARKUP + [ROOT / "watermeter" / "reading_view.py"])
    names = set(re.findall(r"[.#]([A-Za-z][\w-]*)", " ".join(re.findall(r"([^{};]+)\{", css))))
    assert names
    assert [n for n in sorted(names) if not re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", markup)] == []
    defined = set(re.findall(r"(--[\w-]+)\s*:", without_comments((STATIC / "zaehlwerk.css").read_text())))
    assert set(re.findall(r"var\((--[\w-]+)", css + markup)) <= defined


@pytest.mark.parametrize("path", STYLESHEETS, ids=lambda path: path.name)
def test_every_css_block_is_closed(path):
    """An open @media block would swallow the rules of all following pages."""
    depth = 0
    for number, line in enumerate(without_comments(path.read_text()).splitlines(), 1):
        if line.startswith("@media"):
            assert depth == 0, f"line {number}: the block before it is not closed"
        depth += line.count("{") - line.count("}")
        assert depth >= 0, f"line {number}: closes a block that is not open"
    assert depth == 0


# --- Shared controls ---

def tags(path: Path, names: str) -> list[str]:
    """Opening tags in a template or in the HTML that a script builds; attributes may hold > in ${...} or a call."""
    return re.findall(rf"<(?:{names})\b(?:\"[^\"]*\"|'[^']*'|[^>\"'])*>", path.read_text())


def classes(tag: str) -> set[str]:
    found = re.search(r'class="([^"]*)"', tag)
    return set(found[1].split()) if found else set()


@pytest.mark.parametrize("path", MARKUP, ids=lambda path: path.name)
def test_controls_use_the_shared_classes(path):
    for tag in tags(path, "button"):
        assert classes(tag) & {"wm-btn", "tab", "crop", "key"}, tag  # crop: below the rollers, key: the keypad
    for tag in tags(path, "input|select|textarea"):
        kind = re.search(r'\btype="(\w+)"', tag)
        expected = {"hidden": None, "radio": None, "checkbox": None, "range": None, "file": "wm-file"}
        name = expected.get(kind[1] if kind else "text", "wm-input")
        if 'autocomplete="username"' in tag:  # only for password managers
            assert classes(tag) == {"visually-hidden"}, tag
        elif name:
            assert name in classes(tag), tag
    assert not re.search(
        r"""["' ]btn(?:-[\w-]+)?(?=["' ])""",
        " ".join(re.findall(r"(?:class=|className = |, )[\"'][^\"']*[\"']", path.read_text())),
    )


@pytest.mark.parametrize("path", STYLESHEETS + sorted(TEMPLATES.glob("*.html")), ids=lambda path: path.name)
def test_focus_ring_is_never_removed(path):
    assert not re.search(r"outline(?:-width|-style)?:\s*(?:none|0)\b", without_comments(path.read_text()))


def rule(selector: str) -> dict[str, str]:
    return declarations(re.search(rf"^{re.escape(selector)} \{{([^}}]*)\}}", ZAEHLWERK, re.M)[1])


def test_focus_ring_and_touch_targets():
    assert rule(":focus-visible")["outline"] == "2px solid var(--cabinet)"
    for selector in (".wm-btn", ".wm-input", ".wm-check"):
        assert rule(selector)["min-height"] == "44px", selector
    assert "min-height" not in rule(".wm-btn.small")


def test_rail_text_is_not_cut_off():
    assert rule(".wm-rail a")["font"].startswith("400 13px/18px ")
    assert not re.search(r"\.wm-rail[^{}]*\{[^}]*overflow:\s*hidden", ZAEHLWERK)


# --- Contrast ---


def declarations(body: str) -> dict[str, str]:
    return {name.strip(): value.strip() for name, _, value in (d.partition(":") for d in body.split(";")) if value}


def custom_properties(body: str) -> dict[str, str]:
    return {name: value for name, value in declarations(body).items() if name.startswith("--")}


ZAEHLWERK = without_comments((STATIC / "zaehlwerk.css").read_text())
LIGHT = custom_properties(re.search(r"^:root \{([^}]*)\}", ZAEHLWERK, re.M)[1])
DARK = custom_properties(re.search(r'^:root\[data-theme="dark"\] \{([^}]*)\}', ZAEHLWERK, re.M)[1])
SYSTEM_DARK = re.search(
    r'@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme="light"\]\) \{([^}]*)\}', ZAEHLWERK
)[1]
THEMES = {"light": LIGHT, "dark": {**LIGHT, **DARK}}


def resolve(value: str, theme: str) -> str | None:
    """The value as #rrggbb, or None if it is not an opaque colour."""
    while reference := re.fullmatch(r"var\((--[\w-]+)\)", value):
        value = THEMES[theme][reference[1]]
    value = {"white": "#ffffff", "black": "#000000"}.get(value, value).lower()
    if short := re.fullmatch(r"#([0-9a-f])([0-9a-f])([0-9a-f])", value):
        value = "#" + "".join(digit * 2 for digit in short.groups())
    return value if re.fullmatch(r"#[0-9a-f]{6}", value) else None


def luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first: str, second: str) -> float:
    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_contrast_formula():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)


def test_both_dark_themes_are_equal_and_complete():
    """The dark theme exists twice, for the manual choice and for the system setting."""
    assert custom_properties(SYSTEM_DARK) == DARK
    colours = {name for name, value in LIGHT.items() if value.startswith("#")}
    assert colours == set(DARK)


# Text and its surface where they come from different rules. Rules that set both are found below.
TEXT = [
    *((text, surface) for text in ("ink", "ink-2", "cabinet") for surface in ("panel", "plate", "well")),
    ("ink", "check-tint"),
    ("plate", "ink"),
    ("plate", "ink-2"),
    ("roller-ink", "roller"),
    ("roller-dim", "roller"),
    ("on-pointer", "pointer"),
    ("on-cabinet", "cabinet"),
    ("on-cabinet", "cabinet-hover"),
    ("on-check", "check"),
    ("check", "plate"),
]
# Borders of controls, icons, focus ring, bars on their track and marks
GRAPHICS = [
    *(("line-strong", surface) for surface in ("panel", "plate")),
    *(("cabinet", surface) for surface in ("panel", "plate")),
    *((bar, "well") for bar in ("ink-2", "check")),
    ("check-line", "check-tint"),
    ("check-line", "panel"),
]


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("front, back, minimum", [(*pair, 4.5) for pair in TEXT] + [(*pair, 3.0) for pair in GRAPHICS])
def test_token_pairs(theme, front, back, minimum):
    ratio = contrast(THEMES[theme][f"--{front}"], THEMES[theme][f"--{back}"])
    assert ratio >= minimum, f"{front} on {back}: {ratio:.2f}"


def rules_with_both_colours():
    """(place, text, surface) of each CSS rule that sets a text colour and a background."""
    for path in STYLESHEETS:  # test_styles_are_only_in_stylesheets: there are no others
        name = path.name
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", without_comments(path.read_text())):
            found = declarations(body)
            surface = found.get("background", found.get("background-color"))
            if "color" in found and surface:
                yield f"{name}: {' '.join(selector.split())}", found["color"], surface


# The shared components carry the colours of every page, so the check below must have seen them
SHARED_RULES = {
    f"zaehlwerk.css: {selector}"
    for selector in (".wm-btn", ".wm-btn.primary", ".wm-input", ".wm-status.fault", ".wm-rail a[aria-current]")
}


@pytest.mark.parametrize("theme", THEMES)
def test_rules_that_set_text_and_surface(theme):
    checked, unreadable = set(), []
    for place, text, surface in rules_with_both_colours():
        colours = resolve(text, theme), resolve(surface, theme)
        if None in colours:
            assert {text, surface} & {"transparent", "none", "inherit"}, f"{place}: cannot check {text} on {surface}"
            continue
        checked.add(place)
        if contrast(*colours) < 4.5:
            unreadable.append(f"{place}: {contrast(*colours):.2f}")
    assert unreadable == []
    assert SHARED_RULES <= checked


# --- Number and time scripts (D11, D14) ---


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize(
    "zone, expected",
    [
        ("UTC", "24 Dec 2026, 15:13:58"),
        ("Europe/Berlin", "24 Dec 2026, 16:13:58"),
        ("Asia/Tokyo", "25 Dec 2026, 00:13:58"),
        ("America/New_York", "24 Dec 2026, 10:13:58"),
    ],
)
def test_number_and_time_scripts(zone, expected):
    """Point, comma and invalid input; a time of the server in the zone of the browser."""
    result = subprocess.run(
        ["node", "tests/unit/js/number_time_check.js", STATIC / "number.js", STATIC / "time.js", expected],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "TZ": zone},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "number.js and time.js: all checks passed" in result.stdout
