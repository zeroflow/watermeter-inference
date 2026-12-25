#!/usr/bin/env python3
"""Replays outages against a throwaway broker and a throwaway Home Assistant. Never touches a running instance.

Starts its own containers (broker, camera stub, Home Assistant, three watermeter instances) and removes them again.

    docker build -t watermeter-dashboard .
    python3 scripts/health_check.py [--image watermeter-dashboard] [--ha-image IMAGE]

Exit code 0 when every check passed. Takes about two minutes.
"""

import argparse
import http.cookiejar
import json
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "wm-health-check"
NET = PREFIX
TOPIC = "homeassistant/sensor/watermeter/state"
GARDEN = "garden/watermeter"
PORT_A, PORT_HA = 18096, 18097
results: list[bool] = []


def check(ok: object, text: str) -> None:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + text, flush=True)


def docker(*args: str, ok: bool = True) -> str:
    return subprocess.run(["docker", *args], check=ok, capture_output=True, text=True).stdout


def wait_for(condition, seconds: float = 30.0):
    """Poll until the condition returns something true; returns the last value."""
    end = time.monotonic() + seconds
    while True:
        try:
            value = condition()
        except (OSError, KeyError, ValueError):
            value = None
        if value or time.monotonic() > end:
            return value
        time.sleep(0.3)


class Recorder:
    """Every message on the broker, in order. Survives a broker restart."""

    def messages(self, topic: str) -> list[str]:
        lines = docker("logs", f"{PREFIX}-sub", ok=False).splitlines()
        return [line.split(" ", 2)[2] for line in lines if line.count(" ") >= 2 and line.split(" ", 2)[1] == topic]

    def last(self, topic: str) -> str | None:
        found = self.messages(topic)
        return found[-1] if found else None

    def health(self, topic: str = TOPIC) -> dict:
        return json.loads(self.last(f"{topic}/health") or "{}")

    def retained(self, topic: str) -> str:
        """What a client gets that connects now."""
        return docker(
            "run",
            "--rm",
            "--network",
            NET,
            "eclipse-mosquitto:2",
            "mosquitto_sub",
            "-h",
            "broker",
            "-t",
            topic,
            "-C",
            "1",
            "-W",
            "3",
            ok=False,
        ).strip()


class App:
    """HTTP client of instance A."""

    def __init__(self, base: str, password: str) -> None:
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.opener.addheaders = [("X-Requested-With", "watermeter")]
        self.opener.open(base + "/login", urllib.parse.urlencode({"password": password}).encode(), timeout=10)

    def call(self, path: str, body: dict | None = None, method: str = "POST") -> str:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers={"Content-Type": "application/json"}
        )
        return self.opener.open(request, timeout=30).read().decode()

    def status(self) -> dict:
        return json.loads(self.call("/api/status", method="GET"))

    def read_meter(self, times: int = 1) -> dict:
        for _ in range(times):
            try:
                self.call("/api/trigger")
            except urllib.error.HTTPError as error:  # started again too quickly
                if error.code != 429:
                    raise
                time.sleep(int(error.headers["Retry-After"]))
                self.call("/api/trigger")
            time.sleep(0.1)
            wait_for(lambda: not self.status()["processing"], 40)
        return self.status()


class HomeAssistant:
    """Onboards a fresh Home Assistant, adds the MQTT integration and reads entity states."""

    def __init__(self) -> None:
        self.base = f"http://127.0.0.1:{PORT_HA}"
        self.token = None

    def request(self, path: str, body: dict | None = None, form: dict | None = None):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        with urllib.request.urlopen(
            urllib.request.Request(self.base + path, data=data, headers=headers), timeout=20
        ) as r:
            return json.loads(r.read())

    def setup(self) -> None:
        wait_for(lambda: self.request("/api/onboarding"), 120)
        client = self.base + "/"
        user = {"client_id": client, "name": "t", "username": "t", "password": secrets.token_hex(8), "language": "en"}
        code = self.request("/api/onboarding/users", user)["auth_code"]
        form = {"grant_type": "authorization_code", "code": code, "client_id": client}
        self.token = self.request("/auth/token", form=form)["access_token"]
        flow = self.request("/api/config/config_entries/flow", {"handler": "mqtt"})
        other = {"set_client_cert": False, "set_ca_cert": "off", "transport": "tcp"}
        broker = {"broker": "broker", "port": 1883, "other_settings": other}
        if flow["type"] == "menu":
            flow = self.request(f"/api/config/config_entries/flow/{flow['flow_id']}", {"next_step_id": "broker"})
        done = self.request(f"/api/config/config_entries/flow/{flow['flow_id']}", broker)
        if done["type"] != "create_entry":
            raise RuntimeError(f"MQTT integration not created: {done}")

    def entities(self, device: str = "diy_ai_water_meter") -> dict[str, dict]:
        marker = f".{device}_"
        states = self.request("/api/states")
        return {s["entity_id"].split(marker)[1]: s for s in states if marker in s["entity_id"]}


def config(**changes: str) -> str:
    """The one-shot fixture with real regions, but publishing to the throwaway broker."""
    text = (ROOT / "tests/fixtures/oneshot_config.yaml").read_text().replace("watermeter-stub", "camera")
    values = {"client_id": PREFIX, "publish_topic": TOPIC, "enabled": "true", "device_id": "watermeter_ai", **changes}
    text = re.sub(r"(?m)^(mqtt|homeassistant|trigger|health):\n(?:[ \t#].*\n|\n)*", "", text + "\n")
    text = text.replace("plausibility:\n", "plausibility:\n  reanchor_after: 0\n")  # keep rejecting for ever
    return text + f"""
trigger: {{mode: cyclic, cyclic_interval: 3600}}
mqtt:
  broker: broker
  port: 1883
  client_id: {values["client_id"]}
  keepalive: 60
  trigger_topic: {values["client_id"]}/trigger
  trigger_payload: go
  reset_topic: {values["client_id"]}/reset
homeassistant:
  enabled: {values["enabled"]}
  discovery_prefix: homeassistant
  publish_topic: {values["publish_topic"]}
  device_id: {values["device_id"]}
  device: {{name: {values.get("name", "DIY AI Water Meter")}, manufacturer: x, model: x}}
"""


def start_app(name: str, image: str, folder: Path, password: str, text: str, *ports: str) -> None:
    (folder / name).mkdir()
    (folder / name / "config.yaml").write_text(text)
    docker(
        "create",
        "--name",
        f"{PREFIX}-{name}",
        "--network",
        NET,
        *ports,
        "-e",
        f"WATERMETER_ADMIN_PASSWORD={password}",
        image,
    )
    docker("cp", "-q", f"{folder / name}/.", f"{PREFIX}-{name}:/config/")
    docker("start", f"{PREFIX}-{name}")


def start_all(args, folder: Path, password: str) -> None:
    docker("network", "create", NET)
    (folder / "mosquitto.conf").write_text("listener 1883\nallow_anonymous true\n")
    docker("create", "--name", f"{PREFIX}-broker", "--network", NET, "--network-alias", "broker", "eclipse-mosquitto:2")
    docker("cp", "-q", str(folder / "mosquitto.conf"), f"{PREFIX}-broker:/mosquitto/config/mosquitto.conf")
    docker("start", f"{PREFIX}-broker")
    docker("create", "--name", f"{PREFIX}-camera", "--network", NET, "--network-alias", "camera", "nginx:alpine")
    docker(
        "cp", "-q", str(ROOT / "tests/fixtures/meter_snapshot.jpg"), f"{PREFIX}-camera:/usr/share/nginx/html/meter.jpg"
    )
    # Different bytes for each request, like a live camera: the rejections below would not count otherwise
    stub_config = str(ROOT / "tests/fixtures/camera_stub.conf")
    docker("cp", "-q", stub_config, f"{PREFIX}-camera:/etc/nginx/conf.d/default.conf")
    docker("start", f"{PREFIX}-camera")
    docker(
        "run",
        "-d",
        "--name",
        f"{PREFIX}-sub",
        "--network",
        NET,
        "eclipse-mosquitto:2",
        "sh",
        "-c",
        "while true; do mosquitto_sub -h broker -t '#' -F '%U %t %p' -q 1; sleep 0.2; done",
    )
    docker("run", "-d", "--name", f"{PREFIX}-ha", "--network", NET, "-p", f"127.0.0.1:{PORT_HA}:8123", args.ha_image)
    with ThreadPoolExecutor() as pool:
        jobs = [
            pool.submit(start_app, "a", args.image, folder, password, config(), "-p", f"127.0.0.1:{PORT_A}:8001"),
            pool.submit(
                start_app,
                "b",
                args.image,
                folder,
                password,
                config(client_id="garden", publish_topic=GARDEN, device_id="garden", name="Garden Meter"),
            ),
            pool.submit(start_app, "c", args.image, folder, password, config(client_id="silent", enabled="false")),
        ]
        for job in jobs:
            job.result()


def run(args, folder: Path) -> None:
    password = secrets.token_hex(12)
    start_all(args, folder, password)
    broker, ha = Recorder(), HomeAssistant()
    base = f"http://127.0.0.1:{PORT_A}"
    with ThreadPoolExecutor() as pool:
        onboarding = pool.submit(ha.setup)
        wait_for(lambda: urllib.request.urlopen(base + "/health", timeout=2), 60)
        onboarding.result()
    app = App(base, password)

    # The test image cannot give the first value: one digit is not clear, the last one turns. Enter what it shows
    value = wait_for(lambda: app.status()["last_rejected_value"], 40)
    check(value and broker.last(TOPIC) is None, "no first value from an unclear image, nothing is published")
    app.call("/api/set-value", {"value": value})
    app.read_meter()
    health = wait_for(lambda: broker.health().get("last_good_reading") and broker.health(), 40) or broker.health()
    check(
        health.get("reason") == "ok" and app.status()["last_rejected_value"] is None,
        f"reading accepted after the value was entered, health {health.get('reason')}: {health.get('message')}",
    )
    check(wait_for(lambda: broker.last(f"{GARDEN}/availability") == "online"), "second instance is online")

    def state(entity: str) -> str:
        return ha.entities()[entity]["state"]

    wait_for(lambda: state("water_usage") not in ("unknown", "unavailable"), 30)
    states = ha.entities()
    check(len(states) == 24, f"Home Assistant created 24 entities ({len(states)})")
    check(float(states["water_usage"]["state"]) == round(value, 4), "water usage shows the reading")
    check(states["problem"]["state"] == "off" and states["mqtt_connected"]["state"] == "on", "no problem, connected")
    check(states["last_good_reading"]["state"] not in ("unknown", "unavailable"), "last good reading has a time")
    check(states["pipeline_status"]["state"] == "OK", "pipeline status is OK")

    # Separate instances
    docker("stop", f"{PREFIX}-c")
    docker("kill", f"{PREFIX}-b")
    check(wait_for(lambda: broker.last(f"{GARDEN}/availability") == "offline"), "killed second instance is offline")
    check("offline" not in broker.messages(f"{TOPIC}/availability"), "stopping other instances leaves A online")
    check(state("water_usage") != "unavailable", "and its entities available in Home Assistant")

    # Camera failure and recovery
    docker("stop", "-t", "1", f"{PREFIX}-camera")
    app.read_meter()
    check(wait_for(lambda: state("problem") == "on"), "camera off: problem sensor is on")
    problem = ha.entities()["problem"]["attributes"]
    check(
        problem.get("reason") == "pipeline_failed" and "camera" in problem.get("message", ""),
        f"reason: {problem.get('message')}",
    )
    check(state("pipeline_status") == "FAILED", "pipeline status changed without a new value")
    docker("start", f"{PREFIX}-camera")
    time.sleep(1)
    app.read_meter()
    check(wait_for(lambda: state("problem") == "off"), "camera back: problem sensor is off")

    # Switching publishing off and on
    app.call("/api/toggle-ha-publish?enabled=false")
    check(wait_for(lambda: state("water_usage") == "unavailable"), "publishing off: entities are unavailable")
    app.call("/api/toggle-ha-publish?enabled=true")
    check(wait_for(lambda: state("water_usage") != "unavailable"), "publishing on: entities are back")

    # Broker restart
    seen = len(broker.messages(f"{TOPIC}/availability"))
    docker("restart", "-t", "1", f"{PREFIX}-broker")
    back = wait_for(lambda: "online" in broker.messages(f"{TOPIC}/availability")[seen:], 40)
    check(back, "broker restart: online again")
    time.sleep(8)  # long enough for a second reconnect attempt to disturb the connection
    after = broker.messages(f"{TOPIC}/availability")[seen:]
    check(back and "offline" not in after[after.index("online") :], f"and it stays online {after}")

    # The outage of October: every reading rejected, then the service dies
    app.call("/api/set-value", {"value": round(value + 6, 4)})
    good = broker.health()["last_good_reading"]
    app.read_meter(9)
    check(broker.health()["problem"] is False, "9 rejections: no problem yet")
    app.read_meter()
    check(
        wait_for(lambda: broker.health()["reason"] == "rejected_repeatedly", 5),
        f"10 rejections: {broker.health()['message']}",
    )
    check(broker.health()["last_good_reading"] == good, "last good reading did not move")
    check(wait_for(lambda: state("problem") == "on"), "Home Assistant shows the problem")
    docker("kill", f"{PREFIX}-a")
    check(wait_for(lambda: broker.last(f"{TOPIC}/availability") == "offline"), "service killed: broker says offline")
    check(wait_for(lambda: state("water_usage") == "unavailable"), "Home Assistant: water usage unavailable")
    check(state("mqtt_connected") == "off", "Home Assistant: disconnected")
    check(
        "connected" not in (broker.retained(TOPIC) or "connected"), "retained state makes no claim about the connection"
    )
    docker("restart", "-t", "5", f"{PREFIX}-ha")
    restarted = wait_for(lambda: state("mqtt_connected") == "off", 60)
    check(restarted and state("water_usage") == "unavailable", "the same after a restart of Home Assistant")

    # Clean stop
    docker("start", f"{PREFIX}-a")
    check(wait_for(lambda: broker.last(f"{TOPIC}/availability") == "online", 60), "service started: online")
    check(wait_for(lambda: state("water_usage") != "unavailable"), "Home Assistant: available again")
    docker("stop", f"{PREFIX}-a")
    check(wait_for(lambda: broker.last(f"{TOPIC}/availability") == "offline", 1), "clean stop: offline at once")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="watermeter-dashboard")
    parser.add_argument("--ha-image", default="ghcr.io/home-assistant/home-assistant:stable")
    parser.add_argument("--keep", action="store_true", help="keep the containers for a look at their logs")
    args = parser.parse_args()
    names = [f"{PREFIX}-{n}" for n in ("a", "b", "c", "sub", "ha", "camera", "broker")]

    def cleanup() -> None:
        docker("rm", "-f", "-v", *names, ok=False)
        docker("network", "rm", NET, ok=False)

    cleanup()
    folder = Path(tempfile.mkdtemp())
    try:
        run(args, folder)
    finally:
        shutil.rmtree(folder)
        if not args.keep:
            cleanup()
    print(f"{sum(results)} of {len(results)} checks passed")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
