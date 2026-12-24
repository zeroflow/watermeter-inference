#!/usr/bin/env python3
"""Browser acceptance checks of the login against throwaway containers. Never touches a running instance.

Starts its own containers (two seeded, one unconfigured), drives Chrome and removes the containers again.

    docker build -t watermeter-dashboard .
    uv run --no-project --with playwright python scripts/auth_browser_check.py --out /tmp/auth-check

Exit code 0 when every check passed. Screenshots and result.txt are written to --out.
"""

import argparse
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

SNAPSHOT = Path(__file__).resolve().parents[1] / "tests/fixtures/meter_snapshot.jpg"
PORT_A, PORT_B, PORT_SETUP = 18091, 18092, 18093
results: list[tuple[bool, str]] = []


def check(ok: bool, text: str) -> None:
    results.append((bool(ok), text))
    print(("PASS " if ok else "FAIL ") + text, flush=True)


def start(image: str, port: int, password: str | None, host: str) -> str:
    name = f"watermeter-browser-check-{port}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    seed = ["-e", f"WATERMETER_ADMIN_PASSWORD={password}"] if password else []
    subprocess.run(
        ["docker", "run", "-d", "--name", name, "-p", f"{host}:{port}:8001", *seed, image], check=True,
        capture_output=True,
    )
    for _ in range(90):
        try:
            urllib.request.urlopen(f"http://{host}:{port}/health", timeout=2)
            break
        except OSError:
            time.sleep(1)
    else:
        raise RuntimeError(f"{name} did not become healthy")
    if password:
        # A reference image marks the instance as set up; without one the dashboard redirects to the ROI wizard.
        subprocess.run(["docker", "cp", "-q", str(SNAPSHOT), f"{name}:/data/reference_raw.jpg"], check=True)
    return name


def login(page, base: str, password: str) -> None:
    page.goto(base + "/")
    page.fill("#login-password", password)
    page.click("button[type=submit]")
    page.wait_for_url(base + "/")


def session_cookies(context) -> dict:
    return {c["name"]: c for c in context.cookies() if c["name"].startswith("wm_session_")}


def two_instances(browser, base_a, base_b, password, out) -> None:
    context = browser.new_context()
    page = context.new_page()
    login(page, base_a, password)
    login(page, base_b, password)
    cookies = session_cookies(context)
    check(len(cookies) == 2, f"2: two instances on one host set two different cookies ({len(cookies)})")
    check(not any(c["secure"] for c in cookies.values()), "1: session cookie is not Secure over plain HTTP")
    check(all(c["httpOnly"] for c in cookies.values()), "1: session cookie is hidden from scripts")
    page.goto(base_b + "/account")
    page.screenshot(path=out / "2-account-before-logout.png")
    page.locator("form[action='/logout'] button:visible").last.click()
    page.wait_for_url("**/login*")
    page.goto(base_a + "/account")
    check(page.url == base_a + "/account", "2: logging out of one instance keeps the other session")
    page.screenshot(path=out / "2-other-instance-still-logged-in.png")
    context.close()


def session_loss(browser, base, password, out) -> None:
    context = browser.new_context()
    page = context.new_page()
    problems = []
    page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status in (403, 500) else None)
    login(page, base, password)
    page.wait_for_selector("main[hx-get] >> *", state="attached")
    fragments = []
    page.on("response", lambda r: fragments.append(r) if r.url.endswith("/api/status/html") else None)
    page.wait_for_timeout(11000)
    check(len([r for r in fragments if r.status == 200]) >= 2, "1: the dashboard polls while logged in")
    check(not problems, f"1: no 403 or 500 while polling {problems}")
    context.clear_cookies()
    page.wait_for_url("**/login*", timeout=15000)
    check(page.url == base + "/login?next=%2F", f"3: the next poll opens the login page ({page.url})")
    check(page.locator("form[action='/login']").count() == 1 and page.locator("main[hx-get]").count() == 0,
          "3: a real login page, not login HTML inside a fragment")
    page.screenshot(path=out / "3-after-session-loss.png")
    page.fill("#login-password", password)
    page.click("button[type=submit]")
    page.wait_for_url(base + "/")
    check(page.locator("main[hx-get]").count() == 1, "3: login returns to the dashboard")
    context.close()


def restart_and_password_change(playwright, launch, base, password, out) -> str:
    new_password = secrets.token_hex(12)
    with tempfile.TemporaryDirectory() as profile:
        context = playwright.chromium.launch_persistent_context(profile, **launch)
        login(context.new_page(), base, password)
        context.close()
        context = playwright.chromium.launch_persistent_context(profile, **launch)
        page_a = context.new_page()
        page_a.goto(base + "/")
        check(page_a.url == base + "/", "4: still logged in after a browser restart")

        browser_b = playwright.chromium.launch(**launch)
        page_b = browser_b.new_page()
        login(page_b, base, password)

        page_a.goto(base + "/account")
        page_a.fill("#account-current", password)
        page_a.fill("#account-new", new_password)
        page_a.fill("#account-confirm", new_password)
        page_a.click("#change-password-form button[type=submit]")
        page_a.wait_for_selector("#account-message.auth-success")
        page_b.wait_for_url("**/login*", timeout=15000)
        check(True, "4: browser B is sent to login on its next poll after A changed the password")
        page_b.screenshot(path=out / "4-browser-b.png")
        page_a.goto(base + "/")
        check(page_a.url == base + "/", "4: browser A stays logged in")
        page_a.screenshot(path=out / "4-browser-a.png")
        browser_b.close()
        context.close()
    return new_password


def setup_pages(browser, base, out) -> None:
    for theme in ("light", "dark"):
        context = browser.new_context(color_scheme=theme)
        page = context.new_page()
        page.goto(base + "/")
        check(page.url == base + "/setup" and page.locator("nav").count() == 0,
              f"5: first visit shows the setup page without navigation ({theme})")
        page.screenshot(path=out / f"5-setup-{theme}.png")
        context.close()


def phone_navigation(browser, base, password, out) -> None:
    for width in (360, 390):
        for theme in ("light", "dark"):
            context = browser.new_context(
                viewport={"width": width, "height": 780}, color_scheme=theme, is_mobile=True, has_touch=True
            )
            page = context.new_page()
            login(page, base, password)
            page.wait_for_timeout(500)
            overflow = page.evaluate(
                "() => [...document.querySelectorAll('nav a, nav button')].filter(e => e.offsetParent)"
                ".map(e => e.getBoundingClientRect())"
                ".filter(r => r.width && (r.left < -0.5 || r.right > window.innerWidth + 0.5)).length"
            )
            check(overflow == 0, f"6: navigation fits at {width} px ({theme}), {overflow} entries outside")
            page.screenshot(path=out / f"6-nav-{width}-{theme}.png")
            context.close()


def double_submit(browser, base, password) -> None:
    context = browser.new_context()
    page = context.new_page()
    posts = []
    page.on("request", lambda r: posts.append(r) if r.method == "POST" else None)
    page.goto(base + "/login")
    page.fill("#login-password", password)
    page.locator("button[type=submit]").dblclick(no_wait_after=True)
    page.wait_for_url(base + "/")
    check(len(posts) == 1, f"IN-03: a double click sends one login request ({len(posts)})")
    context.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="watermeter-dashboard")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--chrome", default="/usr/bin/google-chrome")
    # The Docker bridge address is reachable only from this host, but unlike localhost it is not a "secure context".
    parser.add_argument("--host", default="172.17.0.1")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    password = secrets.token_hex(12)
    launch = {"executable_path": args.chrome, "headless": True}
    base_a, base_b, base_setup = (f"http://{args.host}:{p}" for p in (PORT_A, PORT_B, PORT_SETUP))
    names = []
    try:
        for port, seed in ((PORT_A, password), (PORT_B, password), (PORT_SETUP, None)):
            names.append(start(args.image, port, seed, args.host))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**launch)
            two_instances(browser, base_a, base_b, password, args.out)
            session_loss(browser, base_a, password, args.out)
            double_submit(browser, base_a, password)
            setup_pages(browser, base_setup, args.out)
            phone_navigation(browser, base_b, password, args.out)
            restart_and_password_change(playwright, launch, base_a, password, args.out)
            browser.close()
    finally:
        for name in names:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    (args.out / "result.txt").write_text("".join(f"{'PASS' if ok else 'FAIL'} {text}\n" for ok, text in results))
    return 0 if results and all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
