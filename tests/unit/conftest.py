"""Unit test fixtures. Real modules are imported once; their outside effects are stubbed per test.

Never edit sys.modules for cv2, openvino, paho or watermeter modules in a test file: cv2 cannot be
initialised twice in one process, and a swapped module leaks into every test that runs later.
"""

import asyncio
import shutil
import socket
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2  # noqa: F401 - imported once, before anything else can import it partially
import openvino
import paho.mqtt.client
import pytest
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import watermeter.app as app_module
import watermeter.routes.auth as auth_routes
import watermeter.routes.pages as pages_module
from watermeter import (
    auth,
    camera_position,
    config_changes,
    inference,
    job_guard,
    recognition,
    url_guard,
    watermeter_service,
)
from watermeter.ratelimit import FailureLimiter


async def _lookup_without_dns(host, port):
    """Numeric forms go through the real resolver, every name is a public documentation address."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)
        return [info[4][0] for info in infos]
    except socket.gaierror:
        return ['127.0.0.1'] if host == 'localhost' else ['192.0.2.10']


@pytest.fixture(autouse=True)
def isolate_outside_world(monkeypatch, tmp_path):
    """No MQTT connection, no DNS, no OpenVINO device and no real service singletons in unit tests.

    monkeypatch undoes all of it after each test, so the result never depends on the test order.
    """
    monkeypatch.setattr(paho.mqtt.client, 'Client', MagicMock(name='mqtt.Client'))
    monkeypatch.setattr(openvino, 'Core', MagicMock(name='openvino.Core'))
    monkeypatch.setattr(url_guard, '_lookup', _lookup_without_dns)
    # Nothing may end the test process
    monkeypatch.setattr(recognition, '_exit', MagicMock(side_effect=AssertionError('the process would have ended')))
    # Collecting pauses on a nearly full disk: the result must not depend on the machine
    monkeypatch.setattr(shutil, 'disk_usage', lambda _path: SimpleNamespace(total=10**12, used=0, free=10**12))
    for name in ('MQTT_USERNAME', 'MQTT_PASSWORD'):  # the shell of the developer can have them
        monkeypatch.delenv(name, raising=False)

    # get_inference_service and get_service are bound by name in several modules: replace every binding.
    replacements = {
        inference.get_inference_service: MagicMock(
            name='get_inference_service', **{'return_value.reader.return_value': None, 'return_value.refusals': {}}
        ),
        watermeter_service.get_service: MagicMock(name='get_service'),
    }
    for name, module in list(sys.modules.items()):
        if name.startswith('watermeter.'):
            for original, stub in replacements.items():
                if getattr(module, original.__name__, None) is original:
                    monkeypatch.setattr(module, original.__name__, stub)

    # A failed password seed blocks the setup page of the process-wide store until the process ends.
    monkeypatch.setattr(auth.get_store(), '_setup_blocked', False)

    # The position of the camera is kept beside the reference image of the test.
    monkeypatch.setattr(camera_position, '_camera_position', camera_position.CameraPosition(tmp_path / 'data'))

    # The cool-down of an action started in one test must not refuse it in the next.
    monkeypatch.setattr(job_guard, '_job_guard', job_guard.JobGuard())

    # An asyncio.Lock belongs to the event loop in which it was contended first; tests use several.
    monkeypatch.setattr(config_changes, '_order', asyncio.Lock())

    # Mounts and routes a test adds to the shared app are removed again.
    monkeypatch.setattr(app_module.app.router, 'routes', list(app_module.app.router.routes))


@pytest.fixture
def mock_service():
    """Mock WatermeterService for API tests."""
    service = MagicMock()
    service.current_state = {
        'processing': False,
        'last_update': '2025-06-01T12:00:00',
        'value': 123.456,
        'previous_value': 123.400,
    }
    service.config = {
        'low_confidence': {'save_path': '/training'},
        'images': {
            'process_separate': False,
            'digits': ['digit_1', 'digit_2'],
            'arrows': ['analog_1'],
        },
        'plausibility': {'enable_consistency_check': True},
    }
    service.mqtt_client = MagicMock()
    service.mqtt_client.is_connected.return_value = True
    service.mqtt_connection.return_value = {'connected': True, 'problem': None}
    return service


# Unit tests only: this password never reaches an image or a running instance.
TEST_ADMIN_PASSWORD = 'test-password-not-a-secret'


@pytest.fixture(scope='session')
def auth_password_hash():
    """scrypt hash of TEST_ADMIN_PASSWORD, computed once per session (about 100 tests use the client)."""
    return auth.hash_password(TEST_ADMIN_PASSWORD)


def _make_client(mock_service, tmp_path, monkeypatch):
    """FastAPI TestClient with mocked services and an empty, isolated credential store.

    Provides a working test client where all heavy services are mocked.
    Uses tmp_path for config file operations and for auth.json.
    """
    monkeypatch.setenv('WATERMETER_AUTH_FILE', str(tmp_path / 'data' / 'auth.json'))
    for _env in (
        'WATERMETER_ADMIN_PASSWORD',
        'WATERMETER_ADMIN_PASSWORD_FILE',
        'WATERMETER_SETUP_TOKEN_REQUIRED',
        'WATERMETER_ALLOWED_ORIGINS',
    ):
        monkeypatch.delenv(_env, raising=False)
    monkeypatch.setattr(auth, '_setup_token', None)

    # Change working directory to tmp_path so config.yaml operations work
    monkeypatch.chdir(tmp_path)

    # Create minimal templates and static dirs for test
    templates_dir = tmp_path / "templates"
    static_dir = tmp_path / "static"
    templates_dir.mkdir()
    static_dir.mkdir()

    # Create minimal template stubs
    for tmpl in ["dashboard.html", "status_fragment.html", "label.html",
                 "roi_config.html", "config_editor.html", "training.html"]:
        (templates_dir / tmpl).write_text("<html>{{ request.url }}</html>")

    # Create a config.yaml
    config_yaml = (
        "images:\n  digits: [digit_1]\n  arrows: [analog_1]\n"
        "mqtt:\n  broker: localhost\n  port: 1883\n"
        "inference:\n  confidence_threshold: 0.6\n"
    )
    (tmp_path / "config.yaml").write_text(config_yaml)

    watermeter_service.get_service.return_value = mock_service

    # A fresh throttle per test so failed logins in one test never lock out the next.
    monkeypatch.setattr(auth_routes, 'limiter', FailureLimiter())

    # Override template/static dirs to use test stubs
    monkeypatch.setattr(pages_module, "templates", Jinja2Templates(directory=str(templates_dir)))
    app_module.app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    from fastapi.testclient import TestClient

    # Use TestClient without lifespan to avoid MQTT startup
    return TestClient(app_module.app, raise_server_exceptions=False)


@pytest.fixture
def test_client(mock_service, tmp_path, monkeypatch, auth_password_hash):
    """TestClient that is logged in by default: a real auth.json plus a cookie minted with auth.issue_token.

    Tests authenticate through the real gate (D-15); production code has no bypass.
    """
    client = _make_client(mock_service, tmp_path, monkeypatch)
    store = auth.get_store()
    assert store.create(auth_password_hash)
    record = store.record()
    client.cookies.set(record.cookie_name, auth.issue_token(record))
    client.headers['X-Requested-With'] = 'watermeter'
    return client


@pytest.fixture
def anon_client(mock_service, tmp_path, monkeypatch):
    """TestClient with no credentials and no password configured (fresh install, setup state)."""
    return _make_client(mock_service, tmp_path, monkeypatch)


@pytest.fixture
def anon_client_configured(mock_service, tmp_path, monkeypatch, auth_password_hash):
    """TestClient on a configured instance but without a cookie or the CSRF header (anonymous visitor)."""
    client = _make_client(mock_service, tmp_path, monkeypatch)
    assert auth.get_store().create(auth_password_hash)
    return client
