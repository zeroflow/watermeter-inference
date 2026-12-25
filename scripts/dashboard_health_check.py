#!/usr/bin/env python3
"""Browser checks of the fault state on Home, the connection banner and the update handling on a throwaway container.

    docker build -t watermeter-dashboard .
    uv run --no-project --with playwright python scripts/dashboard_health_check.py --out /tmp/health-check

Exit code 0 when every check passed. Screenshots are written to --out.
"""

import argparse
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from auth_browser_check import check, login, results, start
from playwright.sync_api import sync_playwright

LOST, UPDATED = "#connection-banner", "#update-banner"
STATUS = ".home .wm-status:visible"


def tick(page, times: int = 1) -> None:
    """Let the page's 15-second check run without waiting for it."""
    for _ in range(times):
        page.clock.run_for(15100)
        page.wait_for_timeout(250)


def open_page(browser, base: str, password: str, path: str = "/", **options):
    context = browser.new_context(**options)
    page = context.new_page()
    page.clock.install()
    login(page, base, password)
    if path != "/":
        page.goto(base + path)
    page.evaluate("window.__same = true")
    return page


def same_document(page) -> bool:
    return page.evaluate("window.__same === true")


def wait_healthy(base: str) -> None:
    for _ in range(120):
        try:
            urllib.request.urlopen(base + "/health", timeout=2)
            return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError("the container did not come back")


def glitches(browser, base, password) -> None:
    page = open_page(browser, base, password)
    page.route("**/health", lambda route: route.abort())
    tick(page, 2)
    check(page.locator(LOST).count() == 0, "two failed checks show no banner")
    tick(page)
    check(page.locator(LOST).count() == 1, "three failed checks in a row show it")
    page.unroute("**/health")
    tick(page)
    check(page.locator(LOST).count() == 0, "one good check removes it")
    page.wait_for_timeout(300)
    check(page.locator(STATUS).count() == 1, "and the status is back")

    def visible(state: bool) -> None:
        page.evaluate(
            "hidden => { Object.defineProperty(document, 'hidden', {value: hidden, configurable: true});"
            "document.dispatchEvent(new Event('visibilitychange')); }",
            not state,
        )

    page.route("**/health", lambda route: route.abort())
    tick(page, 2)
    visible(False)
    tick(page, 20)
    check(page.locator(LOST).count() == 0, "a background tab collects no failures")
    page.unroute("**/health")
    with page.expect_request("**/health", timeout=2000), page.expect_request("**/api/status/html", timeout=2000):
        visible(True)
    page.wait_for_timeout(300)
    check(page.locator(LOST).count() == 0, "returning checks and refreshes at once, without a false warning")
    page.context.close()


def expired_session(browser, base, password) -> None:
    page = open_page(browser, base, password, "/label")
    page.context.clear_cookies()
    tick(page, 4)
    check(page.locator(LOST).count() == 0, "an expired session is not reported as a lost connection")
    page.evaluate("fetch('/api/status')")
    page.wait_for_url("**/login?next=%2Flabel", timeout=5000)
    check(True, "and the next request leads to the login page")
    page.context.close()


def pictures(browser, base, password, out) -> None:
    """The fault state and the banner that replaces it, at phone and desktop size in both themes."""
    for width, height in ((360, 780), (1280, 800)):
        for theme in ("light", "dark"):
            page = open_page(browser, base, password, viewport={"width": width, "height": height}, color_scheme=theme)
            page.wait_for_selector(".wm-status.fault[data-reason=setup_incomplete]")
            text = page.locator(STATUS).inner_text()  # fails if there is more than one
            time_line = page.locator("#reading-time").inner_text()
            check(
                "Setup is not finished" in text and "No accepted reading yet" in time_line,
                f"one status, the fault {width} {theme}",
            )
            page.screenshot(path=out / f"fault-{width}-{theme}.png")
            page.route("**/health", lambda route: route.abort())
            tick(page, 3)
            check(page.locator(STATUS).count() == 0, f"the connection banner replaces the status {width} {theme}")
            page.screenshot(path=out / f"lost-{width}-{theme}.png")
            fits = page.evaluate(
                "() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll("
                "'.wm-banners .wm-status, .home .drums')].every(e => { const r = e.getBoundingClientRect();"
                "return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; })"
            )
            check(fits, f"banners fit at {width} px ({theme})")
            page.context.close()


def restart_and_update(browser, base, password, container, out) -> None:
    dashboard = open_page(browser, base, password)
    editor = open_page(browser, base, password, "/config-editor", viewport={"width": 360, "height": 780})
    editor.fill("#meter-value-input", "12.5")

    subprocess.run(["docker", "stop", "-t", "5", container], check=True, capture_output=True)
    for page in (dashboard, editor):
        tick(page, 3)
        check(page.locator(LOST).count() == 1, "server stopped: connection lost")
    subprocess.run(["docker", "start", container], check=True, capture_output=True)
    wait_healthy(base)
    for page in (dashboard, editor):
        tick(page)
        ok = page.locator(LOST).count() == 0 and page.locator(UPDATED).count() == 0 and same_document(page)
        check(ok, "server back with the same version: banner gone, page not reloaded")

    css = "/app/watermeter/static/zaehlwerk.css"
    subprocess.run(["docker", "exec", container, "sh", "-c", f"echo '/* new version */' >> {css}"], check=True)
    subprocess.run(["docker", "restart", "-t", "5", container], check=True, capture_output=True)
    wait_healthy(base)
    rounds = 0
    while same_document(dashboard) and rounds < 3:  # a request that hung during the restart costs one more round
        tick(dashboard)
        dashboard.wait_for_load_state()
        rounds += 1
    check(not same_document(dashboard), f"new version: the dashboard reloads itself (round {rounds})")
    dashboard.evaluate("window.__same = true")
    tick(dashboard, 3)
    check(same_document(dashboard) and dashboard.locator(UPDATED).count() == 0, "and only once")
    for _ in range(3):
        if not editor.locator(UPDATED).count():
            tick(editor)
    check(editor.locator(UPDATED).count() == 1, "new version: the editor shows a notice")
    check(editor.input_value("#meter-value-input") == "12.5" and same_document(editor), "unsaved input is kept")
    editor.screenshot(path=out / "updated-360.png")
    with editor.expect_navigation(timeout=5000):
        editor.click(f"{UPDATED} button")
    tick(editor)
    check(editor.locator(UPDATED).count() == 0, "reloading removes the notice")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="watermeter-dashboard")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--chrome", default="/usr/bin/google-chrome")
    parser.add_argument("--host", default="172.17.0.1")
    parser.add_argument("--port", type=int, default=18098)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    password = secrets.token_hex(12)
    base, container = f"http://{args.host}:{args.port}", f"watermeter-browser-check-{args.port}"
    try:
        start(args.image, args.port, password, args.host)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.chrome, headless=True)
            glitches(browser, base, password)
            expired_session(browser, base, password)
            pictures(browser, base, password, args.out)
            restart_and_update(browser, base, password, container, args.out)
            browser.close()
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)
    return 0 if results and all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
