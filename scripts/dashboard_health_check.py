#!/usr/bin/env python3
"""Browser checks of the fault state on Home, lost connections and the update handling on a throwaway container.

A second container of the same image serves the test image as the camera, so that Home shows an accepted
reading once its first value was entered.

    docker build -t watermeter-dashboard .
    uv run --no-project --with playwright==1.66.1 python scripts/dashboard_health_check.py --out /tmp/health-check

Exit code 0 when every check passed. Screenshots are written to --out, after a failure also the container log.
The Docker workflow runs this against the new image before it is pushed.
"""

import argparse
import re
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from auth_browser_check import SNAPSHOT, check, login, results, start
from playwright.sync_api import sync_playwright

LOST, UPDATED = "#connection-banner", "#update-banner"
STATUS = ".home .wm-status:visible"
ACCEPTED = "#reading .wm-status.accepted"
FIRST_VALUE = "#reading .wm-status.check:has-text('No meter value yet')"
CONFIG = SNAPSHOT.with_name("oneshot_config.yaml")  # its regions match the test image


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


def start_camera(image: str, name: str) -> str:
    """Serve the test image from a container and return its URL. The app refuses loopback addresses."""
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    command = ["docker", "run", "-d", "--name", name, "-v", f"{SNAPSHOT}:/srv/meter.jpg:ro", "--entrypoint", "python3"]
    subprocess.run([*command, image, "-m", "http.server", "80", "-d", "/srv"], check=True, capture_output=True)
    address = subprocess.run(
        ["docker", "inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", name],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return f"http://{address}/meter.jpg"


def set_up_readings(container: str, base: str, camera_url: str, out: Path) -> None:
    """Give the container a camera and regions. It takes a reading at every start, but none gives the first value."""
    config = re.sub(r'(?m)^  src: .*$', f'  src: "{camera_url}"', CONFIG.read_text())
    # The test image has two positions the models are less sure of. They must not turn "Accepted" into a check.
    config = re.sub(r"(?m)^  confidence_threshold: 0\.8$", "  confidence_threshold: 0.3", config)
    # The value that is entered by hand must be there after a restart
    config = re.sub(r"(?m)^persistence:\n  enabled: false$", "persistence:\n  enabled: true", config)
    (out / "config.yaml").write_text(config)
    subprocess.run(["docker", "cp", "-q", str(out / "config.yaml"), f"{container}:/config/config.yaml"], check=True)
    # Without models the start installs the supplied ones again and enters their paths in the new config
    subprocess.run(["docker", "exec", container, "sh", "-c", "rm -rf /app/models/*"], check=True)
    subprocess.run(["docker", "restart", "-t", "5", container], check=True, capture_output=True)
    wait_healthy(base)


def enter_first_value(browser, base, password, out) -> None:
    """The test image cannot give the first value: one digit is not clear, the last one turns. Enter what it shows."""
    page = open_page(browser, base, password, viewport={"width": 360, "height": 780})
    page.wait_for_selector(FIRST_VALUE, timeout=60000)
    text = page.locator(STATUS).inner_text()
    check("Enter the value of the meter on the Config page" in text, "first value: Home says how to end the wait")
    check(page.locator(ACCEPTED).count() == 0, "first value: nothing is called accepted")
    page.screenshot(path=out / "first-value-360.png", full_page=True)
    value = page.evaluate("fetch('/api/status').then(r => r.json()).then(s => s.total_value)")

    page.goto(base + "/config-editor")
    page.fill("#meter-value-input", str(value))
    page.click("#set-value-form button[type=submit]")
    page.click("#correct-dialog-confirm")
    page.wait_for_selector("#message-toast:has-text('Meter set to')", timeout=30000)
    page.goto(base + "/")
    page.wait_for_selector(ACCEPTED, timeout=10000)
    check(f"{value:.4f}" in shown_value(page), "first value: the entered one counts at once")
    page.context.close()


def shown_value(page) -> str:
    return page.locator("#reading .drums:visible").get_attribute("aria-label")


def refresh_fails(browser, base, password, out) -> None:
    """The server answers /health, but Home gets no new reading."""
    failures = {
        "no answer": lambda route: route.abort(),
        "an error": lambda route: route.fulfill(status=500, body="error"),
    }
    for name, fail in failures.items():
        page = open_page(browser, base, password)
        page.wait_for_selector(ACCEPTED, timeout=60000)
        value = shown_value(page)
        page.route("**/api/status/html", fail)
        for _ in range(4):  # refreshes, which come every 5 seconds
            page.clock.run_for(5100)
            page.wait_for_timeout(250)
        check(page.locator(ACCEPTED).is_hidden(), f"refresh gets {name}: the reading is no longer called accepted")
        check(
            page.locator(STATUS).count() == 1 and page.locator("#refresh-failed").is_visible(),
            f"refresh gets {name}: the one status says that the page is out of date",
        )
        check(shown_value(page) == value, f"refresh gets {name}: the old value stays visible")
        check(page.locator(LOST).count() == 0, f"refresh gets {name}: no lost connection, /health answers")
        page.screenshot(path=out / f"refresh-{name.replace(' ', '-')}.png")
        page.unroute("**/api/status/html")
        page.wait_for_selector(ACCEPTED, timeout=10000)
        check(page.locator(STATUS).count() == 1, f"refresh gets {name}: the next good one brings the status back")
        page.context.close()


def restart_and_update(browser, base, password, container, out) -> None:
    dashboard = open_page(browser, base, password)
    dashboard.wait_for_selector(ACCEPTED, timeout=60000)
    value = shown_value(dashboard)
    editor = open_page(browser, base, password, "/config-editor", viewport={"width": 360, "height": 780})
    editor.fill("#meter-value-input", "12.5")

    subprocess.run(["docker", "stop", "-t", "5", container], check=True, capture_output=True)
    for page in (dashboard, editor):
        tick(page, 3)
        check(page.locator(LOST).count() == 1, "server stopped: connection lost")
    check(dashboard.locator(STATUS).count() == 0, "server stopped: the reading is no longer called accepted")
    check(shown_value(dashboard) == value, "server stopped: the old value stays visible")
    dashboard.screenshot(path=out / "lost-accepted.png")
    subprocess.run(["docker", "start", container], check=True, capture_output=True)
    wait_healthy(base)
    for page in (dashboard, editor):
        for _ in range(3):  # a request that hung during the restart costs one more round
            if page.locator(LOST).count():
                tick(page)
        ok = page.locator(LOST).count() == 0 and page.locator(UPDATED).count() == 0 and same_document(page)
        check(ok, "server back with the same version: banner gone, page not reloaded")
    dashboard.wait_for_selector(ACCEPTED, timeout=60000)
    check(dashboard.locator(STATUS).count() == 1, "server back: the next reading is called accepted again")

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
    camera = f"{container}-camera"
    passed = False
    try:
        start(args.image, args.port, password, args.host)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.chrome, headless=True)
            try:
                glitches(browser, base, password)
                expired_session(browser, base, password)
                pictures(browser, base, password, args.out)
                set_up_readings(container, base, start_camera(args.image, camera), args.out)
                enter_first_value(browser, base, password, args.out)
                refresh_fails(browser, base, password, args.out)
                restart_and_update(browser, base, password, container, args.out)
            except Exception:
                pages = [page for context in browser.contexts for page in context.pages]
                for number, page in enumerate(pages):
                    page.screenshot(path=args.out / f"stopped-here-{number}.png")
                raise
            finally:
                browser.close()
        passed = bool(results) and all(ok for ok, _ in results)
    finally:
        if not passed:
            with open(args.out / "container.log", "w") as log:
                subprocess.run(["docker", "logs", container], stdout=log, stderr=subprocess.STDOUT)
        subprocess.run(["docker", "rm", "-f", container, camera], capture_output=True)
    print(f"{sum(ok for ok, _ in results)} of {len(results)} checks passed")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
