"""Security headers on every response, the frame_ancestors setting and the self-hosted htmx."""

import hashlib
import logging
import re
from pathlib import Path

import pytest
import yaml

import watermeter.app as app_module
from watermeter import auth, config_utils, security_headers, watermeter_service
from watermeter.auth_middleware import AuthMiddleware

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "watermeter" / "templates"
VENDOR = ROOT / "watermeter" / "static" / "vendor"
HOME_ASSISTANT = "http://homeassistant.local:8123"


@pytest.fixture(autouse=True)
def fresh_cache():
    """The cache also keeps the log quiet, so every test starts with an empty one."""
    security_headers._frame_ancestors.cache_clear()


def directives(response) -> dict:
    """The policy as {directive: value}."""
    policy = response.headers["content-security-policy"]
    return dict(part.split(" ", 1) for part in policy.split("; "))


def assert_protected(response, frame_ancestors="'self'"):
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "same-origin"
    assert directives(response)["frame-ancestors"] == frame_ancestors


@pytest.fixture(params=[None, [HOME_ASSISTANT]], ids=["default", "configured"])
def expected(request, mock_service):
    """Runs a test without and with the setting; returns the expected frame-ancestors value."""
    if request.param is None:
        return "'self'"
    mock_service.config["security"] = {"frame_ancestors": request.param}
    return f"'self' {HOME_ASSISTANT}"


def test_middleware_is_outside_the_login_gate():
    """user_middleware is ordered from the outside in."""
    order = [m.cls for m in app_module.app.user_middleware]
    assert order.index(security_headers.SecurityHeadersMiddleware) == 0 < order.index(AuthMiddleware)


def test_pages_api_static_and_404(test_client, expected):
    """Normal answers and unknown paths carry the headers."""
    for path, status in (("/label", 200), ("/api/status", 200), ("/static/zaehlwerk.css", 200), ("/nope", 404)):
        response = test_client.get(path)
        assert response.status_code == status, path
        assert_protected(response, expected)
    assert test_client.get("/static/missing.js").status_code == 404
    assert_protected(test_client.get("/static/missing.js"), expected)


def test_refusals_of_the_gate(anon_client_configured, expected):
    """401, the redirect to the login and the 403 for a cross-site request."""
    client = anon_client_configured
    refused = client.get("/api/status")
    assert refused.status_code == 401
    assert_protected(refused, expected)
    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 303
    assert_protected(redirect, expected)
    cross_site = client.post("/login", headers={"Sec-Fetch-Site": "cross-site"})
    assert cross_site.status_code == 403
    assert_protected(cross_site, expected)


def test_unavailable_store(anon_client, monkeypatch, expected):
    """The 503 of a damaged credential store."""
    monkeypatch.setattr(auth.AuthStore, "state", lambda self: auth.AuthState.UNAVAILABLE)
    response = anon_client.get("/")
    assert response.status_code == 503
    assert_protected(response, expected)


def test_unexpected_error(test_client, expected):
    """Starlette's own 500 is sent outside all middleware; ours carries the headers."""

    @app_module.app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    response = test_client.get("/boom")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert_protected(response, expected)


def test_unexpected_error_still_reaches_the_server(test_client):
    """The exception is re-raised, so the server logs it."""

    @app_module.app.get("/boom")
    def boom():
        raise RuntimeError("for the log")

    test_client._transport.raise_server_exceptions = True
    with pytest.raises(RuntimeError, match="for the log"):
        test_client.get("/boom")


def test_policy_allows_only_the_app_and_the_editor_package(test_client):
    """No other host, no eval; blob only for the worker, data only for images."""
    policy = directives(test_client.get("/label"))
    assert policy["default-src"] == "'self'"
    assert policy["object-src"] == policy["base-uri"] == "'none'"
    assert policy["form-action"] == "'self'"
    hosts = set(re.findall(r"https?://\S+", " ".join(policy.values())))
    assert hosts == {"https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/"}
    assert "unsafe-eval" not in str(policy)
    assert "'unsafe-inline'" not in policy["script-src"]
    assert [name for name, value in policy.items() if "blob:" in value] == ["worker-src"]
    assert [name for name, value in policy.items() if "data:" in value] == ["img-src"]


def test_editor_url_is_covered_by_the_policy():
    """The page and the policy must name the same version."""
    script = (ROOT / "watermeter/static/config-editor.js").read_text()
    urls = re.findall(r"https://[^'\"]+", script)
    assert urls and all(url.startswith(security_headers.EDITOR_CDN) for url in urls)


def test_changed_setting_applies_without_restart(test_client, mock_service):
    """reload_config replaces the dict; the next response uses the new one."""
    assert_protected(test_client.get("/label"))
    mock_service.config = {**mock_service.config, "security": {"frame_ancestors": [HOME_ASSISTANT + "/"]}}
    assert_protected(test_client.get("/label"), f"'self' {HOME_ASSISTANT}")


@pytest.mark.parametrize(
    "security",
    [
        None,
        "text",
        [],
        {},
        {"frame_ancestors": None},
        {"frame_ancestors": []},
        {"frame_ancestors": 5},
        {"frame_ancestors": {"a": 1}},
        {"frame_ancestors": ["*"]},
        {"frame_ancestors": ["https:"]},
        {"frame_ancestors": ["homeassistant.local"]},
        {"frame_ancestors": ["http://*.example.org"]},
        {"frame_ancestors": ["http://ha.example.org/path"]},
        {"frame_ancestors": ["http://ha.example.org; script-src *"]},
        {"frame_ancestors": ["http://ha.example.org http://other.example.org"]},
        {"frame_ancestors": ["http://ha.example.org\n"]},
        {"frame_ancestors": ["http://ha.example.org\r\nX-Injected: 1"]},
        {"frame_ancestors": [None, 1, ["http://ha.example.org"]]},
    ],
)
def test_unusable_setting_keeps_the_default(test_client, mock_service, security):
    """A mistake never opens the UI to more sites and never breaks a response."""
    mock_service.config["security"] = security
    response = test_client.get("/label")
    assert response.status_code == 200
    assert_protected(response)
    assert "x-injected" not in response.headers


def test_unusable_entry_is_logged_once_and_the_others_work(test_client, mock_service, caplog):
    """The log names the entry, but not on every request."""
    mock_service.config["security"] = {"frame_ancestors": ["ha.example.org", HOME_ASSISTANT]}
    with caplog.at_level(logging.WARNING, logger="watermeter.security_headers"):
        for _ in range(3):
            assert_protected(test_client.get("/label"), f"'self' {HOME_ASSISTANT}")
    assert len(caplog.records) == 1
    assert "'ha.example.org'" in caplog.text


def test_missing_service_keeps_the_default(test_client, monkeypatch):
    """Without a service the header still refuses other sites."""
    monkeypatch.setattr(watermeter_service, "get_service", lambda: 1 / 0)
    assert "frame-ancestors 'self'" in security_headers.content_security_policy()


def test_schema_and_default_config():
    """The shipped config is valid, and the schema tells an origin from anything else."""
    config = yaml.safe_load((ROOT / "config.yaml").read_text())
    assert config["security"] == {"frame_ancestors": []}
    assert config_utils.validate_config_schema(config)["valid"]
    for entries, valid in (([HOME_ASSISTANT], True), (["ha.example.org"], False), (HOME_ASSISTANT, False)):
        config["security"]["frame_ancestors"] = entries
        assert config_utils.validate_config_schema(config)["valid"] is valid, entries
    del config["security"]
    assert config_utils.validate_config_schema(config)["valid"]


def test_no_template_loads_foreign_code():
    """Every page works without internet access: scripts, styles and images come from the app."""
    for template in TEMPLATES.glob("*.html"):
        html = template.read_text()
        assert "unpkg" not in html, template.name
        loaded = re.findall(r"<(?:script|link|img|iframe)\b[^>]*?\b(?:src|href)=[\"']((?:https?:)?//[^\"']+)", html)
        assert loaded == [], template.name


def test_vendored_files_match_their_checksums():
    """The files are the published ones, and the dashboard uses the listed version."""
    listed = dict(re.findall(r"^\| `([^`]+)` .*`([0-9a-f]{64})` \|$", (VENDOR / "README.md").read_text(), re.M))
    assert set(listed) == {path.name for path in VENDOR.glob("*.js")} != set()
    for name, checksum in listed.items():
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == checksum
        assert f"/static/vendor/{name}" in (TEMPLATES / "dashboard.html").read_text()
