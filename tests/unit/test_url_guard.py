"""The server contacts only allowed addresses (outbound-url-guard spec): the guard, its callers and the routes."""

import ast
import asyncio
import logging
import re
import socket
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import yaml
from jinja2 import Environment, FileSystemLoader

import watermeter
import watermeter.routes.mqtt as mqtt_module
from tests.unit.test_consecutive_failures import make_failing_service, make_succeeding
from tests.unit.test_mqtt_routes import accept_login
from tests.unit.test_oneshot import _make_minimal_config, _make_mock_inference_service, _write_config_yaml
from watermeter import url_guard
from watermeter.elapsed import AcceptedAt
from watermeter.health import format_age
from watermeter.image_pipeline import ImagePipeline
from watermeter.oneshot import run_one_shot
from watermeter.url_guard import FETCH_ERRORS, REFUSED_RANGES, UrlRefused, check_url, fetch

PACKAGE = Path(watermeter.__file__).parent
METADATA = "http://169.254.169.254/latest"
IMAGE = (Path(__file__).parents[1] / "fixtures" / "meter_snapshot.jpg").read_bytes()


def check(url):
    asyncio.run(check_url(url))


def resolve_to(monkeypatch, *addresses):
    """Every host name resolves to these addresses."""
    monkeypatch.setattr(url_guard, "_lookup", AsyncMock(return_value=list(addresses)))


def as_sent(response: httpx.Response) -> httpx.Response:
    """The response as a network connection delivers it: nobody has read its body yet."""
    return httpx.Response(response.status_code, headers=response.headers, stream=httpx.ByteStream(response.content))


def refuse_connection():
    raise ConnectionRefusedError("refused")


@pytest.fixture
def camera(monkeypatch):
    """Real httpx clients on a fake transport that records the requests."""
    state = MagicMock(requests=[], clients=0, answer=lambda request: httpx.Response(200, content=IMAGE))

    def handler(request):
        state.requests.append(str(request.url))
        return as_sent(state.answer(request))

    real_client = httpx.AsyncClient

    def client(**kwargs):
        state.clients += 1
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    return state


class TestAddresses:
    @pytest.mark.parametrize(
        "host",
        [
            "192.168.1.20",
            "10.0.0.5",
            "172.16.3.4",
            "100.64.0.1",  # carrier-grade NAT
            "100.127.255.254",
            "192.0.2.10",
            "8.8.8.8",
            "[fd12:3456::1]",
            "[2001:db8::1]",
            "[::ffff:192.168.1.20]",
            "3232235796",  # 192.168.1.20
            "0xc0a80114",
            "192.168.276",  # 192.168.1.20
            "cam.example",
        ],
    )
    def test_allowed(self, host):
        """Home networks and public addresses, in every notation."""
        check(f"http://{host}/img.jpg")
        check(f"https://{host}:8443/img.jpg")

    @pytest.mark.parametrize(
        "host, kind",
        [
            ("127.0.0.1", "loopback"),
            ("127.8.9.10", "loopback"),
            ("localhost", "loopback"),
            ("2130706433", "loopback"),
            ("0x7f000001", "loopback"),
            ("0x7f.0.0.1", "loopback"),
            ("127.1", "loopback"),
            ("127\u30020\u30020\u30021", "loopback"),  # ideographic full stops
            ("[::1]", "loopback"),
            ("[0:0:0:0:0:0:0:1]", "loopback"),
            ("[::ffff:127.0.0.1]", "loopback"),
            ("[::ffff:7f00:1]", "loopback"),
            ("[::127.0.0.1]", "reserved"),
            ("[64:ff9b::7f00:1]", "reserved"),
            ("0.0.0.0", "unspecified"),
            ("0", "unspecified"),
            ("[::]", "unspecified"),
            ("169.254.169.254", "link-local"),
            ("2852039166", "link-local"),
            ("[fe80::1]", "link-local"),
            ("[fe80::1%25eth0]", "link-local"),
            ("[::ffff:169.254.169.254]", "link-local"),
            ("224.0.0.1", "multicast"),
            ("[ff02::1]", "multicast"),
            ("240.0.0.1", "reserved"),
            ("255.255.255.255", "reserved"),
            ("[4000::1]", "reserved"),
        ],
    )
    def test_refused(self, host, kind):
        """The reason names the range."""
        with pytest.raises(UrlRefused, match=f"points at a {kind} address"):
            check(f"http://user:pw@{host}:8080/img.jpg")

    def test_mapped_address_is_named_in_its_ipv4_form(self):
        """Python versions print the mapped form differently."""
        with pytest.raises(UrlRefused, match=r"\(127\.0\.0\.1\)"):
            check("http://[::ffff:7f00:1]/")

    def test_octal_form_is_refused_as_malformed(self):
        """httpx does not send it either."""
        with pytest.raises(httpx.InvalidURL):
            check("http://0177.0.0.1/")

    @pytest.mark.parametrize("addresses", [("192.168.1.20", "127.0.0.1"), ("2001:db8::1", "fe80::1%eth0")])
    def test_name_with_mixed_results(self, monkeypatch, addresses):
        """One refused address is enough, since the connection may use any of them."""
        resolve_to(monkeypatch, *addresses)
        with pytest.raises(UrlRefused):
            check("http://cam.example/")

    @pytest.mark.parametrize(
        "url", ["file:///etc/passwd", "ftp://cam.example/a", "cam.example/a", "//cam.example/a", ""]
    )
    def test_other_schemes(self, url):
        with pytest.raises(UrlRefused, match="http:// or https://"):
            check(url)

    def test_missing_host_is_malformed(self):
        with pytest.raises(httpx.InvalidURL):
            check("http:///img.jpg")

    @pytest.mark.parametrize(
        "error", [socket.gaierror(-2, "Name or service not known"), UnicodeError("label too long")]
    )
    def test_unknown_name_is_a_connection_error(self, monkeypatch, error):
        """Not a refusal: the name may work again later."""
        monkeypatch.setattr(url_guard, "_lookup", AsyncMock(side_effect=error))
        with pytest.raises(httpx.ConnectError):
            check("http://cam.example/")

    def test_slow_lookup_times_out(self, monkeypatch):
        async def never(host, port):
            await asyncio.Event().wait()

        monkeypatch.setattr(url_guard, "_lookup", never)
        with pytest.raises(httpx.ConnectTimeout):
            asyncio.run(check_url("http://cam.example/", 0.01))

    def test_table_agrees_with_the_standard_library(self):
        """First and last address of every range are refused; neighbours that ipaddress calls special are too."""
        for networks in REFUSED_RANGES.values():
            for network in networks:
                for address in (network[0], network[-1]):
                    # 0.0.0.0/8 is "this network" (RFC 1122), of which ipaddress knows only the first address
                    special = (
                        address.is_loopback
                        or address.is_unspecified
                        or address.is_link_local
                        or address.is_multicast
                        or address.is_reserved
                    )
                    assert special or str(network) == "0.0.0.0/8", address
                    assert url_guard.refused_range(str(address)), address


class TestFetch:
    def test_refused_url_is_not_requested(self, camera):
        with pytest.raises(UrlRefused):
            asyncio.run(fetch(METADATA, 5))
        assert camera.requests == []

    def test_lan_camera_is_fetched(self, camera):
        assert asyncio.run(fetch("http://192.168.1.20/img.jpg", 5)).content == IMAGE

    @pytest.mark.parametrize("target", ["http://127.0.0.1/a", "http://u:hidden@cam2.example/a?token=hidden", "/login"])
    def test_redirect_is_not_followed(self, camera, target):
        """The reason names the target without credentials and says what to do."""
        camera.answer = lambda request: httpx.Response(302, headers={"location": target})
        with pytest.raises(UrlRefused, match="redirects to http://.*enter the final address") as refused:
            asyncio.run(fetch("http://u:hidden@192.168.1.20/img.jpg", 5))
        assert len(camera.requests) == 1
        assert "hidden" not in str(refused.value)

    def test_other_status_is_a_fetch_error(self, camera):
        for status in (304, 404):
            camera.answer = lambda request, status=status: httpx.Response(status)
            with pytest.raises(FETCH_ERRORS):
                asyncio.run(fetch("http://192.168.1.20/img.jpg", 5))

    def test_separate_images_share_one_client(self, camera):
        """An ESP32 has few sockets."""
        images = {"src": "http://192.168.1.20/a/all.jpg", "digits": ["d1", "d2"], "arrows": ["a1"], "fetch_delay": 0}
        assert len(asyncio.run(ImagePipeline({"images": images}).fetch_images())) == 3
        assert camera.clients == 1
        assert camera.requests[0] == "http://192.168.1.20/a/d1.jpg"

    def test_pipeline_passes_the_refusal_on(self, camera):
        """Both modes, so the service can tell it from an unreachable camera."""
        pipeline = ImagePipeline({"images": {"src": METADATA, "digits": ["d1"], "arrows": []}})
        for method in (pipeline.fetch_images, pipeline.fetch_whole_image):
            with pytest.raises(UrlRefused):
                asyncio.run(method())
        assert camera.requests == []

    def test_only_the_guard_talks_http(self):
        """A new fetch elsewhere in the package would bypass the guard."""
        clients = {"httpx", "httpcore", "requests", "aiohttp", "urllib3", "urllib.request", "http.client", "socket"}
        found = set()
        for path in PACKAGE.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
                if any(name == c or name.startswith(c + ".") for name in names for c in clients):
                    found.add(str(path.relative_to(PACKAGE)))
        assert found == {"url_guard.py"}


class TestOneShot:
    def test_refused_url(self, tmp_path, monkeypatch, caplog, camera):
        config = _make_minimal_config()
        config["images"]["src"] = METADATA
        monkeypatch.setattr("watermeter.oneshot.get_inference_service", _make_mock_inference_service)
        assert asyncio.run(run_one_shot(_write_config_yaml(str(tmp_path), config))) == 1
        assert "The camera address is not allowed: it points at a link-local address" in caplog.text
        assert camera.requests == []


class TestRoutes:
    @pytest.fixture
    def config_file(self, test_client, mock_service, tmp_path):
        mock_service.reload_config.return_value = {}
        return tmp_path / "config.yaml"

    def save(self, client, config_file, src):
        config = yaml.safe_load(config_file.read_text())
        config["images"]["src"] = src
        return client.post("/api/config/save", json={"content": yaml.safe_dump(config)})

    @pytest.mark.parametrize(
        "src, reason",
        [
            (METADATA, "link-local"),
            ("http://2130706433/", "loopback"),
            ("ftp://cam.example/", "http://"),
            ("http://cam.example:x/", "not valid"),
        ],
    )
    def test_yaml_editor_refuses(self, test_client, mock_service, config_file, camera, src, reason):
        """400 with the reason; nothing is stored, applied or requested."""
        before = config_file.read_text()
        response = self.save(test_client, config_file, src)
        assert response.status_code == 400
        assert response.json()["success"] is False
        assert reason in response.json()["message"]
        assert config_file.read_text() == before
        mock_service.reload_config.assert_not_called()
        assert camera.requests == []

    def test_yaml_editor_checks_after_restoring_credentials(self, test_client, config_file):
        """The stored credentials are back in the URL when it is checked, and not in the answer."""
        config_file.write_text(
            config_file.read_text().replace("images:\n", "images:\n  src: http://u:hidden@127.0.0.1/a\n")
        )
        content = test_client.get("/api/config").json()["content"]
        response = test_client.post("/api/config/save", json={"content": content})
        assert response.status_code == 400
        assert "loopback" in response.json()["message"]
        assert "hidden" not in response.text

    def test_yaml_editor_accepts_lan_and_unknown_names(self, test_client, config_file, monkeypatch):
        """An unknown name does not block other settings: the camera or the DNS may be down."""
        assert self.save(test_client, config_file, "http://192.168.1.20/a").status_code == 200
        monkeypatch.setattr(url_guard, "_lookup", AsyncMock(side_effect=socket.gaierror(-2, "unknown")))
        assert self.save(test_client, config_file, "http://cam.example/a").status_code == 200
        assert yaml.safe_load(config_file.read_text())["images"]["src"] == "http://cam.example/a"

    def test_wizard_refuses(self, test_client, config_file, camera):
        before = config_file.read_text()
        response = test_client.post("/api/roi/image-source", json={"url": METADATA})
        assert response.status_code == 400
        assert "link-local" in response.json()["message"]
        assert camera.requests == []
        camera.answer = lambda request: httpx.Response(301, headers={"location": "https://cam.example/new.jpg"})
        response = test_client.post("/api/roi/image-source", json={"url": "http://cam.example/a.jpg"})
        assert response.status_code == 400
        assert "redirects to https://cam.example/new.jpg" in response.json()["message"]
        assert config_file.read_text() == before

    def test_reload_image_refuses(self, test_client, mock_service, camera):
        mock_service.config["images"]["src"] = METADATA
        response = test_client.post("/api/roi/fetch-image")
        assert response.status_code == 400
        assert "link-local" in response.json()["message"]
        assert camera.requests == []


class TestBroker:
    @pytest.fixture
    def broker(self, monkeypatch):
        client = MagicMock()
        accept_login(client)
        monkeypatch.setattr(mqtt_module, "mqtt_client_class", MagicMock(return_value=client))
        return client

    @pytest.mark.parametrize(
        "host, port", [("127.0.0.1", 1883), ("localhost", 22), ("169.254.169.254", 80), ("::1", 1)]
    )
    def test_refused(self, test_client, broker, host, port):
        """The saved broker is localhost:1883; other ports and spellings are not covered by it."""
        response = test_client.post("/api/mqtt/test", json={"broker": host, "port": port})
        assert response.status_code == 400
        assert "cannot be tested" in response.json()["message"]
        broker.connect.assert_not_called()

    @pytest.mark.parametrize(
        "host, connected", [("localhost", "localhost"), ("192.168.1.5", "192.168.1.5"), ("broker.example", "192.0.2.10")]
    )
    def test_saved_and_lan_brokers_are_tested(self, test_client, broker, host, connected):
        """A name is replaced by its checked address. The saved broker (localhost) is not checked, so it stays."""
        assert test_client.post("/api/mqtt/test", json={"broker": host, "port": 1883}).json()["success"] is True
        broker.connect.assert_called_once_with(connected, 1883, 5)

    def test_every_checked_address_of_a_name_is_tried(self, test_client, broker, monkeypatch):
        resolve_to(monkeypatch, "2001:db8::1", "192.0.2.7")
        broker.connect.side_effect = lambda host, *args: None if host == "192.0.2.7" else refuse_connection()
        assert test_client.post("/api/mqtt/test", json={"broker": "broker.example"}).json()["success"] is True
        assert [call.args[0] for call in broker.connect.call_args_list] == ["2001:db8::1", "192.0.2.7"]

    def test_unknown_name_is_a_failed_connection(self, test_client, broker, monkeypatch):
        monkeypatch.setattr(url_guard, "_lookup", AsyncMock(side_effect=socket.gaierror(-2, "unknown name")))
        response = test_client.post("/api/mqtt/test", json={"broker": "broker.example", "port": 1883})
        assert response.status_code == 200
        assert "Connection failed" in response.json()["message"] and "unknown name" in response.json()["message"]


class TestServiceState:
    @pytest.fixture
    def service(self):
        """A running install whose camera address is refused since the update."""
        svc = make_failing_service()
        svc.config["images"]["src"] = "http://u:hidden@127.0.0.1/img.jpg"
        svc.config["trigger"] = {"mode": "cyclic", "cyclic_interval": 60}
        svc._state.started_at -= 3600
        svc._state.accepted_at = AcceptedAt.now()
        svc.previous_value = 1.0
        pipeline = ImagePipeline(svc.config)

        async def fetch_whole_image():
            pipeline.config = svc.config
            return await pipeline.fetch_whole_image()

        svc.fetch_whole_image = fetch_whole_image
        return svc

    def read(self, svc):
        asyncio.run(svc.process_reading())
        return svc.current_state["health"]

    def test_dedicated_error_logged_once(self, service, camera, caplog):
        caplog.set_level(logging.INFO)
        for _ in range(3):
            health = self.read(service)
        assert health["problem"] is True
        assert health["reason"] == "camera_address_refused"
        assert health["message"] == "The camera address is not allowed: it points at a loopback address (127.0.0.1)."
        assert [r.levelname for r in caplog.records].count("ERROR") == 1
        assert "hidden" not in caplog.text + str(service.current_state)
        assert service.previous_value == 1.0
        assert camera.requests == []

    def test_unreachable_camera_is_another_error(self, service, camera):
        """Also directly after a refusal."""

        def unreachable(request):
            raise httpx.ConnectError("no route")

        self.read(service)
        camera.answer = unreachable
        service.config["images"]["src"] = "http://192.168.1.20/img.jpg"
        assert self.read(service)["reason"] == "pipeline_failed"

    def test_error_ends_with_the_address(self, service, camera):
        """A changed address drops the error at once, a good reading makes the health ok."""
        self.read(service)
        service.config["images"]["src"] = "http://192.168.1.20/img.jpg"
        assert service.refresh_health().reason == "pipeline_failed"
        make_succeeding(service)
        assert self.read(service)["reason"] == "ok"

    def test_unfinished_setup_ranks_first(self, service):
        self.read(service)
        service.config["detection"]["digits"]["rois"] = []
        assert service.refresh_health().reason == "setup_incomplete"

    def test_dashboard_links_to_the_setting(self, service):
        self.read(service)
        env = Environment(loader=FileSystemLoader(str(PACKAGE / "templates")), autoescape=True)
        env.filters["age"] = format_age
        html = env.get_template("status_fragment.html").render(view=service.reading_view())
        status = re.search(r'<section [^>]*data-reason="camera_address_refused".*?</section>', html, re.S)
        assert "The camera address is not allowed" in status.group()
        assert 'href="/roi-config?setup=1"' in status.group()


def test_readme_lists_the_refused_ranges():
    """The upgrade note and the guard name the same networks."""
    readme = (PACKAGE.parent / "README.md").read_text()
    section = readme.split("### Addresses the server contacts\n", 1)[1].split("\n#", 1)[0]
    documented = {}
    for kind, networks in re.findall(r"^\| ([\w-]+) \| (.*) \|$", section, re.M):
        documented[kind.lower()] = set(re.findall(r"`([0-9a-f.:]+/\d+)`", networks))
    documented.pop("range", None)
    assert documented == {kind: {str(n) for n in networks} for kind, networks in REFUSED_RANGES.items()}
