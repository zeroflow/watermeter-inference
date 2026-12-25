"""Size limit for request bodies: refused with 413 while the body arrives, before a route processes it."""

import asyncio
import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

import watermeter.app as app_module
from watermeter import auth
from watermeter.body_limit import MAX_BODY_BYTES, MAX_ZIP_BYTES, UPLOAD_PATH, BodyLimitMiddleware

CHUNK = 64 * 1024
MB = 1024 * 1024
SECURITY_HEADERS = ("x-content-type-options", "referrer-policy", "content-security-policy")


def _run(app, path="/api/x", headers=(), chunk=b"x" * CHUNK, chunks=None, method="POST"):
    """Call an ASGI app. ``chunks=None`` sends endlessly. Returns status, headers, body and the bytes it took."""
    taken = 0
    sent = []

    async def receive():
        nonlocal taken
        assert taken <= 300 * MB, "the body is read without a limit"
        taken += len(chunk)
        return {"type": "http.request", "body": chunk, "more_body": chunks is None or taken < chunks * len(chunk)}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver"), *headers],
        "client": ("192.0.2.1", 1234),
        "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    starts = [m for m in sent if m["type"] == "http.response.start"]
    assert len(starts) == 1
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return starts[0]["status"], {k.decode(): v.decode() for k, v in starts[0]["headers"]}, body, taken


async def _reading_app(scope, receive, send):
    """Reads the whole body and answers with its size."""
    size = 0
    while True:
        message = await receive()
        size += len(message["body"])
        if not message["more_body"]:
            break
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": str(size).encode()})


def _swallowing_app(status):
    """Turns every error of reading into its own answer, like the routes with a broad ``except`` do."""

    async def app(scope, receive, send):
        try:
            await _reading_app(scope, receive, send)
        except Exception:
            await send({"type": "http.response.start", "status": status, "headers": []})
            await send({"type": "http.response.body", "body": b"own answer"})

    return app


# --- the middleware alone ---


def test_endless_body_without_length_is_refused_while_reading():
    status, _, body, taken = _run(BodyLimitMiddleware(_reading_app))
    assert status == 413
    assert taken <= MAX_BODY_BYTES + CHUNK
    data = json.loads(body)
    assert data["success"] is False
    assert "10 MB" in data["message"]
    assert data["detail"] == data["message"]  # the ZIP upload shows this field


def test_declared_length_above_the_limit_is_refused_unread():
    length = str(MAX_BODY_BYTES + 1).encode()
    status, _, _, taken = _run(BodyLimitMiddleware(_reading_app), headers=[(b"content-length", length)])
    assert (status, taken) == (413, 0)


@pytest.mark.parametrize("length", [b"10", b"-1", b"abc", b"\xb2", b"9" * 5000, b""], ids=lambda v: repr(v[:9]))
def test_wrong_length_does_not_lift_the_limit(length):
    status, _, _, taken = _run(BodyLimitMiddleware(_reading_app), headers=[(b"content-length", length)])
    assert status == 413
    assert taken <= MAX_BODY_BYTES + CHUNK


@pytest.mark.parametrize("own_status", [200, 400, 500])
def test_answer_of_a_route_that_swallows_the_error_is_replaced(own_status):
    status, _, body, _ = _run(BodyLimitMiddleware(_swallowing_app(own_status)))
    assert status == 413
    assert b"own answer" not in body


def test_exactly_the_limit_is_accepted():
    status, _, body, _ = _run(BodyLimitMiddleware(_reading_app), chunks=MAX_BODY_BYTES // CHUNK)
    assert (status, body) == (200, str(MAX_BODY_BYTES).encode())


def test_page_gets_plain_text():
    status, headers, body, _ = _run(BodyLimitMiddleware(_reading_app), path="/somewhere")
    assert status == 413
    assert headers["content-type"].startswith("text/plain")
    assert b"too large" in body


def test_upload_has_its_own_limit():
    app = BodyLimitMiddleware(_reading_app)
    big = b"x" * (4 * MB)
    status, _, _, _ = _run(app, path=UPLOAD_PATH, chunk=big, chunks=50)  # 200 MB
    assert status == 200
    status, _, body, taken = _run(app, path=UPLOAD_PATH, chunk=big)
    assert status == 413
    assert taken <= MAX_ZIP_BYTES + 2 * len(big)
    assert "200 MB" in json.loads(body)["detail"]


def test_error_of_the_app_is_passed_on():
    async def broken(scope, receive, send):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        _run(BodyLimitMiddleware(broken))


# --- the real app ---


@pytest.fixture
def logged_in(test_client):
    """Headers of a logged-in page script."""
    cookie = "; ".join(f"{k}={v}" for k, v in test_client.cookies.items())
    return [(b"cookie", cookie.encode()), (b"x-requested-with", b"watermeter")]


JSON_TYPE = (b"content-type", b"application/json")
FORM_TYPE = (b"content-type", b"application/x-www-form-urlencoded")
MULTIPART = (b"content-type", b"multipart/form-data; boundary=b")


@pytest.mark.parametrize(
    "path",
    [
        "/api/submit-training",  # parsed by FastAPI
        "/api/mqtt/config",  # reads the body itself and answers errors with 500
        "/api/roi/image-source",
        "/api/config/save",
        "/api/training-data/bulk-delete",
    ],
)
def test_logged_in_oversized_body_is_refused(logged_in, path):
    status, headers, body, taken = _run(app_module.app, path=path, headers=[*logged_in, JSON_TYPE])
    assert status == 413
    assert taken <= MAX_BODY_BYTES + CHUNK
    assert "too large" in json.loads(body)["message"]
    for name in SECURITY_HEADERS:
        assert name in headers


def test_refused_upload_is_not_read_to_the_end(logged_in):
    status, headers, body, taken = _run(
        app_module.app,
        path=UPLOAD_PATH,
        headers=[*logged_in, MULTIPART, (b"content-length", str(MAX_ZIP_BYTES + MB).encode())],
    )
    assert (status, taken) == (413, 0)
    assert "200 MB" in json.loads(body)["detail"]
    assert "content-security-policy" in headers


@pytest.mark.parametrize("path", ["/api/submit-training", UPLOAD_PATH, "/logout", "/health"])
def test_anonymous_body_is_never_read(anon_client_configured, path):
    status, headers, _, taken = _run(app_module.app, path=path, headers=[JSON_TYPE])
    assert taken == 0
    assert status in (303, 401, 405)
    assert "content-security-policy" in headers


@pytest.mark.parametrize("path", ["/login", "/setup"])
def test_open_forms_have_a_small_limit(anon_client, auth_password_hash, path):
    if path == "/login":
        assert auth.get_store().create(auth_password_hash)
    status, headers, _, taken = _run(app_module.app, path=path, headers=[FORM_TYPE], chunk=b"x" * 1024)
    assert status == 413
    assert taken <= 17 * 1024
    assert "content-security-policy" in headers


def test_oversized_image_stores_nothing(test_client, mock_service, tmp_path):
    """Scenario "Oversized image"."""
    mock_service.config = {"low_confidence": {"save_path": str(tmp_path / "training")}}
    payload = {"id": "digit_1", "model": "digits", "image_base64": "A" * MAX_BODY_BYTES}
    resp = test_client.post("/api/submit-training", json=payload)
    assert resp.status_code == 413
    assert not (tmp_path / "training").exists()

    payload["image_base64"] = "QUJD"
    assert test_client.post("/api/submit-training", json=payload).status_code == 200
    assert [p.read_bytes() for p in (tmp_path / "training").rglob("*.jpg")] == [b"ABC"]


def test_upload_above_the_json_limit_reaches_the_route(test_client, monkeypatch, tmp_path):
    """A ZIP between 10 and 200 MB is still imported."""
    import watermeter.routes.training as training

    def redirect(path):
        return Path(str(path).replace("/training", str(tmp_path / "training"), 1))

    monkeypatch.setattr(training, "Path", redirect)
    picture = io.BytesIO()
    Image.new("RGB", (8, 8)).save(picture, "JPEG")
    image = picture.getvalue() + bytes(11 * MB)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("3_a.jpg", image)
    resp = test_client.post(UPLOAD_PATH, data={"type": "digits"}, files={"file": ("t.zip", data.getvalue())})
    assert resp.status_code == 200, resp.text
    assert resp.json()["images"] == 1
    assert (tmp_path / "training/digits/ground_truth/3/3_a.jpg").stat().st_size == len(image)


def test_path_of_an_oversized_request_cannot_add_log_lines(caplog):
    _run(BodyLimitMiddleware(_reading_app), path="/api/x\n2026-01-01 INFO Login from 192.0.2.1")
    (message,) = [r.getMessage() for r in caplog.records]
    assert message.startswith("Refused POST /api/x\\n2026-01-01 INFO Login")
