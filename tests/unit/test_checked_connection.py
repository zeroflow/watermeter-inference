"""A fetch connects to an address that was checked, and reads no endless answer (outbound-url-guard spec)."""

import asyncio
import gzip
import logging
import shutil
import ssl
import subprocess
import zlib
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from tests.unit.test_consecutive_failures import make_failing_service
from watermeter import url_guard
from watermeter.image_pipeline import ImagePipeline
from watermeter.url_guard import FETCH_ERRORS, AnswerTooLarge, UrlRefused, fetch, session

MB = 1024 * 1024
NAME = "camera.example"


@asynccontextmanager
async def server(answer, host="127.0.0.1", tls=None):
    """A camera that records the head of every request and the number of connections."""
    state = type("Server", (), {"heads": [], "connections": 0})()

    async def handle(reader, writer):
        state.connections += 1
        try:
            while True:
                state.heads.append((await reader.readuntil(b"\r\n\r\n")).decode())
                for piece in answer() if callable(answer) else [answer]:
                    writer.write(piece)
                    await writer.drain()
                if callable(answer):
                    break
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    running = await asyncio.start_server(handle, host, 0, ssl=tls)
    state.port = running.sockets[0].getsockname()[1]
    try:
        yield state
    finally:
        running.close()


@pytest.fixture
def resolve(monkeypatch):
    """Let the name have these addresses. Loopback is allowed, because the servers of these tests are there."""
    monkeypatch.setattr(url_guard, "refused_range", lambda address: None)

    def to(*addresses):
        lookup = AsyncMock(return_value=list(addresses))
        monkeypatch.setattr(url_guard, "_lookup", lookup)
        return lookup

    return to


OK = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nimage"


class TestAddress:
    def test_connects_to_the_checked_address(self, resolve):
        """The name does not exist for the real resolver, so a second lookup would fail."""
        lookup = resolve("127.0.0.1")

        async def run():
            async with server(OK) as camera:
                response = await fetch(f"http://user:p%40w@{NAME}:{camera.port}/a/img.jpg?x=1", 5)
                return response, camera

        response, camera = asyncio.run(run())
        assert response.content == b"image"
        assert lookup.await_count == 1
        (head,) = camera.heads
        assert head.startswith("GET /a/img.jpg?x=1 HTTP/1.1\r\n")
        assert f"\r\nHost: {NAME}:{camera.port}\r\n" in head and head.lower().count("\r\nhost:") == 1
        assert "\r\nAuthorization: Basic dXNlcjpwQHc=\r\n" in head

    @pytest.mark.parametrize("by_name", [False, True])
    def test_ipv6(self, resolve, by_name):
        resolve("::1")

        async def run():
            async with server(OK, "::1") as camera:
                host = NAME if by_name else "[::1]"
                await fetch(f"http://{host}:{camera.port}/", 5)
                assert f"\r\nHost: {host}:{camera.port}\r\n" in camera.heads[0]

        asyncio.run(run())

    def test_next_address_if_the_first_does_not_answer(self, resolve, monkeypatch):
        """The other images of the reading go straight to the address that worked, over one connection."""
        resolve("127.0.0.2", "127.0.0.1")
        tried, real = [], url_guard._get

        async def get(client, url, address, timeout):
            tried.append(address)
            return await real(client, url, address, timeout)

        monkeypatch.setattr(url_guard, "_get", get)

        async def run():
            async with server(OK) as camera, session(5) as fetch_one:
                for _ in range(3):
                    assert (await fetch_one(f"http://{NAME}:{camera.port}/")).content == b"image"
                return camera

        camera = asyncio.run(run())
        assert len(camera.heads) == 3 and camera.connections == 1
        assert tried == ["127.0.0.2"] + ["127.0.0.1"] * 3

    def test_dead_address_costs_little(self, monkeypatch, resolve):
        """The last one gets the whole time, because there is nothing else to try."""
        resolve("192.0.2.1", "192.0.2.2")
        waits = []

        def handler(request):
            waits.append((request.url.host, request.extensions["timeout"]["connect"]))
            raise httpx.ConnectTimeout("")

        real = httpx.AsyncClient
        monkeypatch.setattr(httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler), **k))
        for timeout in (30, None, 1):
            with pytest.raises(httpx.ConnectTimeout):
                asyncio.run(fetch(f"http://{NAME}/", timeout))
        assert waits == [(f"192.0.2.{n}", t) for t in (30, None, 1) for n, t in ((1, min(t or 3, 3)), (2, t))]

    def test_error_after_the_connection_is_not_repeated(self, resolve):
        """The camera got the request: another address would not help."""
        resolve("127.0.0.1", "127.0.0.2")

        async def run():
            async with server(lambda: [b""]) as camera:
                with pytest.raises(httpx.RemoteProtocolError):
                    await fetch(f"http://{NAME}:{camera.port}/", 5)
                return camera.connections

        assert asyncio.run(run()) == 1

    def test_proxy_of_the_environment_is_not_used(self, resolve, monkeypatch):
        """It would look up and connect by itself."""
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, "http://127.0.0.1:9")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        resolve("127.0.0.1")

        async def run():
            async with server(OK) as camera:
                return (await fetch(f"http://{NAME}:{camera.port}/", 5)).content

        assert asyncio.run(run()) == b"image"

    @pytest.mark.parametrize(
        "location, named", [("/login", f"http://{NAME}:%d/login"), ("http://127.0.0.1/a", "http://127.0.0.1/a")]
    )
    def test_redirect_names_the_host_and_not_its_address(self, resolve, location, named):
        resolve("127.0.0.1")

        async def run():
            head = f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\n\r\n".encode()
            async with server(head) as camera:
                with pytest.raises(UrlRefused) as refused:
                    await fetch(f"http://{NAME}:{camera.port}/x", 5)
                assert len(camera.heads) == 1
                return str(refused.value), named.replace("%d", str(camera.port))

        reason, target = asyncio.run(run())
        assert f"redirects to {target}. " in reason


class TestCertificate:
    @pytest.fixture
    def tls(self, tmp_path, monkeypatch):
        """A server certificate for NAME only, trusted through SSL_CERT_FILE."""
        if not shutil.which("openssl"):
            pytest.skip("needs openssl")
        command = "openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout key.pem -out cert.pem"
        names = ["-subj", f"/CN={NAME}", "-addext", f"subjectAltName=DNS:{NAME}"]
        subprocess.run([*command.split(), *names], cwd=tmp_path, check=True, capture_output=True, timeout=60)
        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "cert.pem"))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
        context.asked = []
        context.sni_callback = lambda connection, name, _: context.asked.append(name)
        return context

    def test_is_checked_with_the_name(self, tls, resolve):
        resolve("127.0.0.1")

        async def run():
            async with server(OK, tls=tls) as camera:
                assert (await fetch(f"https://{NAME}:{camera.port}/", 5)).content == b"image"
                for other in ("other.example", "127.0.0.1"):
                    with pytest.raises(httpx.ConnectError, match="(?i)certificate"):
                        await fetch(f"https://{other}:{camera.port}/", 5)

        asyncio.run(run())
        assert tls.asked[:2] == [NAME, "other.example"]


def endless(head):
    def answer():
        yield head
        while True:
            yield bytes(MB)

    return answer


class TestSize:
    @pytest.fixture(autouse=True)
    def small_limit(self, monkeypatch, resolve):
        resolve("127.0.0.1")
        monkeypatch.setattr(url_guard, "MAX_ANSWER_MB", 2)

    def get(self, answer):
        async def run():
            async with server(answer) as camera:
                return (await fetch(f"http://{NAME}:{camera.port}/", 5)).content

        return asyncio.run(asyncio.wait_for(run(), 20))

    @pytest.mark.parametrize(
        "answer",
        [
            endless(b"HTTP/1.1 200 OK\r\n\r\n"),
            endless(b"HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\n"),
            lambda: [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"]
            + [b"100000\r\n" + bytes(MB) + b"\r\n"] * 3,
        ],
    )
    def test_too_large(self, answer):
        with pytest.raises(AnswerTooLarge, match="larger than 2 MB"):
            self.get(answer)

    def test_packed_answer_counts_unpacked(self):
        packed = gzip.compress(bytes(3 * MB))
        head = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(packed)
        with pytest.raises(AnswerTooLarge):
            self.get(lambda: [head + packed])

    def test_packed_answer_is_unpacked_once(self):
        packed = gzip.compress(b"image")
        head = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(packed)
        assert self.get(lambda: [head + packed]) == b"image"

    def test_unpacking_stops_at_the_limit(self, monkeypatch):
        """64 MB in one small piece: never more than the limit is unpacked."""
        packed, sizes, real = gzip.compress(bytes(64 * MB)), [], zlib.decompressobj

        class Unpacker:
            def __init__(self, **kwargs):
                self.real = real(**kwargs)

            def decompress(self, *args):
                sizes.append(len(piece := self.real.decompress(*args)))
                return piece

        monkeypatch.setattr(url_guard.zlib, "decompressobj", Unpacker)
        head = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n" % len(packed)
        with pytest.raises(AnswerTooLarge):
            self.get(lambda: [head + packed])
        assert sizes and sum(sizes) == 2 * MB + 1

    def test_data_after_the_packed_answer_counts(self):
        """A complete packed image followed by endless data, which unpacks to nothing."""
        head = b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n\r\n"
        with pytest.raises(AnswerTooLarge):
            self.get(endless(head + gzip.compress(b"image")))

    @pytest.mark.parametrize("packing", [b"gzip, gzip", b"br"])
    def test_other_packing_is_a_fetch_error(self, packing):
        packed = gzip.compress(gzip.compress(bytes(3 * MB)))
        head = b"HTTP/1.1 200 OK\r\nContent-Encoding: %s\r\nContent-Length: %d\r\n\r\n" % (packing, len(packed))
        with pytest.raises(httpx.DecodingError):
            self.get(lambda: [head + packed])

    def test_damaged_packed_answer_is_a_fetch_error(self):
        with pytest.raises(httpx.DecodingError):
            self.get(lambda: [b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 5\r\n\r\nimage"])

    def test_exactly_the_limit(self):
        assert len(self.get(lambda: [b"HTTP/1.1 200 OK\r\n\r\n", bytes(2 * MB)])) == 2 * MB

    @pytest.mark.parametrize("length", [b"9", b"abc"])
    def test_wrong_length_is_a_fetch_error(self, length):
        with pytest.raises(FETCH_ERRORS):
            self.get(lambda: [b"HTTP/1.1 200 OK\r\nContent-Length: " + length + b"\r\n\r\nimage"])

    @pytest.mark.parametrize("separate", [False, True])
    def test_home_says_it_in_plain_words(self, separate, caplog):
        """An expected failure: the last value stays, and the log has no traceback."""
        caplog.set_level(logging.INFO)
        service = make_failing_service()
        service.previous_value = 1.0

        async def run():
            async with server(endless(b"HTTP/1.1 200 OK\r\n\r\n")) as camera:
                src = f"http://{NAME}:{camera.port}/img.jpg"
                service.config["images"] = {"src": src, "digits": ["d1"], "arrows": [], "process_separate": separate}
                pipeline = ImagePipeline(service.config)
                service.fetch_images, service.fetch_whole_image = pipeline.fetch_images, pipeline.fetch_whole_image
                await service.process_reading()

        asyncio.run(run())
        health = service.current_state["health"]
        assert health["reason"] == "pipeline_failed"
        assert health["message"] == (
            "The camera did not deliver an image: The answer of the camera is larger than 2 MB."
        )
        assert service.previous_value == 1.0
        assert "Traceback" not in caplog.text

    def test_wizard_and_reload_say_it(self, test_client, mock_service, tmp_path):
        async def run(call):
            async with server(endless(b"HTTP/1.1 200 OK\r\n\r\n")) as camera:
                return await asyncio.to_thread(call, f"http://{NAME}:{camera.port}/img.jpg")

        before = (tmp_path / "config.yaml").read_text()
        answer = asyncio.run(run(lambda url: test_client.post("/api/roi/image-source", json={"url": url})))
        assert answer.json()["success"] is False and "larger than 2 MB" in answer.json()["message"]
        assert (tmp_path / "config.yaml").read_text() == before

        def reload(url):
            mock_service.config["images"]["src"] = url
            return test_client.post("/api/roi/fetch-image")

        answer = asyncio.run(run(reload))
        assert answer.status_code == 502 and "larger than 2 MB" in answer.json()["message"]


def test_limit_is_documented():
    readme = (Path(__file__).parents[2] / "README.md").read_text()
    assert f"| Answer of the camera | {url_guard.MAX_ANSWER_MB} MB |" in readme
