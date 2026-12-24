"""Shell helpers of the debug scripts: .env parsing and readable failures."""

import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _dotenv_get(tmp_path, content, name="WATERMETER_ADMIN_PASSWORD"):
    env_file = tmp_path / ".env"
    env_file.write_bytes(content.encode())
    return subprocess.run(
        ["bash", "-c", 'source scripts/dotenv.sh; dotenv_get "$1" "$2"', "_", str(env_file), name],
        cwd=ROOT, capture_output=True, text=True, timeout=10,
    )


@pytest.mark.parametrize(
    "line,expected",
    [
        ("WATERMETER_ADMIN_PASSWORD='pa$HOME #1 word'", "pa$HOME #1 word"),
        ('WATERMETER_ADMIN_PASSWORD="pa$HOME #1 word"', "pa$HOME #1 word"),
        ("WATERMETER_ADMIN_PASSWORD=pa$$w#rd", "pa$$w#rd"),
        ("WATERMETER_ADMIN_PASSWORD=two words # a comment", "two words"),
        ("export WATERMETER_ADMIN_PASSWORD='x' # a comment", "x"),
        ("WATERMETER_ADMIN_PASSWORD=$(touch pwned)`id`", "$(touch pwned)`id`"),
        ("WATERMETER_ADMIN_PASSWORD=windows-line\r", "windows-line"),
        ("WATERMETER_ADMIN_PASSWORD=first\nWATERMETER_ADMIN_PASSWORD=last", "last"),
        ("WATERMETER_ADMIN_PASSWORD=", ""),
    ],
)
def test_dotenv_values_are_never_expanded(tmp_path, line, expected):
    result = _dotenv_get(tmp_path, line)
    assert (result.returncode, result.stdout) == (0, expected + "\n")


def test_dotenv_missing_or_similar_names(tmp_path):
    result = _dotenv_get(tmp_path, "# WATERMETER_ADMIN_PASSWORD=x\nWATERMETER_ADMIN_PASSWORD_FILE=/y\n")
    assert (result.returncode, result.stdout) == (1, "")


def test_shell_value_wins_over_dotenv(tmp_path):
    (tmp_path / ".env").write_text("A=file\nB=file\n")
    result = subprocess.run(
        ["bash", "-ec", 'source scripts/dotenv.sh; dotenv_export "$1" A B C; echo "$A $B ${C-unset}"', "_",
         str(tmp_path / ".env")],
        cwd=ROOT, capture_output=True, text=True, timeout=10, env={**os.environ, "A": "shell"},
    )
    assert result.stdout == "shell file unset\n", result.stderr


def test_auth_smoke_names_the_failing_step():
    result = subprocess.run(
        ["bash", "scripts/auth_smoke.sh", "http://127.0.0.1:9", "pw"],
        cwd=ROOT, capture_output=True, text=True, timeout=20, env={**os.environ, "AUTH_SMOKE_TRIES": "1"},
    )
    assert result.returncode == 1
    assert "FAIL health" in result.stderr


def test_auth_smoke_reports_a_dropped_connection():
    """curl failing inside a check prints the check's FAIL line instead of ending the script silently."""

    class HealthOnly(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                self.send_response(200)
                self.end_headers()
            # anything else: close the connection without an answer

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), HealthOnly)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            ["bash", "scripts/auth_smoke.sh", f"http://127.0.0.1:{server.server_port}", "pw"],
            cwd=ROOT, capture_output=True, text=True, timeout=20,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert result.returncode == 1
    assert "FAIL anonymous /api/status is refused" in result.stderr and "curl exit" in result.stderr
