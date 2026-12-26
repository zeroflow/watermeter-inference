"""Saving config.yaml: all or nothing, one at a time, in order (configuration-storage spec)."""

import ast
import asyncio
import errno
import os
import re
import shutil
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import yaml

import watermeter.app as app_module
from watermeter import config_utils
from watermeter.scheduling import DEFAULT_CYCLIC_INTERVAL_S, trigger_settings

PACKAGE = Path(config_utils.__file__).parent
CONFIG = """\
# top comment
images:
  digits: [digit_1]  # the digits
  arrows: [analog_1]
mqtt:
  broker: broker.example
  port: 1883
  password: 'S3cret#pw'
inference:
  confidence_threshold: 0.6
"""


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG)
    return path


def set_port(port):
    def update(config):
        config["mqtt"]["port"] = port

    return update


def fail_after(monkeypatch, name, number, error=errno.ENOSPC):
    """Let the given call of an os function fail, like a full disk or a crash between two steps."""
    real, calls = getattr(os, name), []

    def call(*args, **kwargs):
        calls.append(args)
        if len(calls) == number:
            raise OSError(error, os.strerror(error))
        return real(*args, **kwargs)

    monkeypatch.setattr(os, name, call)
    return calls


@pytest.fixture
def bind_mount(monkeypatch):
    """The kernel answers EBUSY when a mount point is replaced."""

    def replace(*args, **kwargs):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))

    monkeypatch.setattr(os, "replace", replace)


def names(path):
    return sorted(p.name for p in path.parent.iterdir())


class TestReplacing:
    @pytest.mark.parametrize("function", ["write", "fsync"])
    def test_full_disk_keeps_the_old_file(self, path, monkeypatch, function):
        fail_after(monkeypatch, function, 1)
        with pytest.raises(OSError, match="No space left"):
            config_utils.update_config(path, set_port(1884))
        assert path.read_text() == CONFIG
        assert names(path) == ["config.yaml"]

    def test_config_that_cannot_be_dumped(self, path):
        with pytest.raises(Exception):
            config_utils.update_config(path, lambda config: config["mqtt"].update(port=object()))
        assert path.read_text() == CONFIG

    def test_leftover_of_a_crash_is_removed(self, path):
        """The process ended between writing the new file and replacing the old one."""
        (path.parent / ".config.yaml.tmp").write_text("half a fi")
        assert config_utils.load_config(path)["mqtt"]["port"] == 1883
        config_utils.update_config(path, set_port(1884))
        assert names(path) == ["config.yaml"]

    def test_symbolic_link_stays(self, tmp_path, path):
        (tmp_path / "app").mkdir()
        link = tmp_path / "app" / "config.yaml"
        link.symlink_to(path)
        inode = path.stat().st_ino
        config_utils.update_config(link, set_port(1884))
        assert link.is_symlink()
        assert yaml.safe_load(path.read_text())["mqtt"]["port"] == 1884
        assert path.stat().st_ino != inode  # replaced, not written in place
        assert names(link) == ["config.yaml"]

    @pytest.mark.parametrize("mode", [0o600, 0o640, 0o666])
    def test_mode_stays(self, path, mode):
        path.chmod(mode)
        config_utils.update_config(path, set_port(1884))
        assert stat.S_IMODE(path.stat().st_mode) == mode

    def test_mode_of_older_versions_becomes_private(self, path, monkeypatch):
        """0644 came from the first start, not from the owner. The new password is never in a file with that mode."""
        path.chmod(0o644)
        modes, real = [], os.write

        def look(fd, data):
            modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
            return real(fd, data)

        monkeypatch.setattr(os, "write", look)
        config_utils.update_config(path, set_port(1884))
        assert set(modes) == {0o600}
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_reading_changes_no_mode(self, path):
        path.chmod(0o644)
        config_utils.load_config(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o644

    def test_access_list_stays(self, path, monkeypatch):
        """With one, 0600 would lock out the users it names."""
        path.chmod(0o644)
        monkeypatch.setattr(os, "listxattr", lambda *a, **k: ["system.posix_acl_access"] if a[0] == path else [])
        config_utils.update_config(path, set_port(1884))
        assert stat.S_IMODE(path.stat().st_mode) == 0o644

    def test_file_of_another_user_keeps_its_mode(self, path, monkeypatch):
        """For example with user mapping on a network share: the app could lose access."""
        path.chmod(0o644)
        monkeypatch.setattr(os, "geteuid", lambda: path.stat().st_uid + 1)
        config_utils.update_config(path, set_port(1884))
        assert stat.S_IMODE(path.stat().st_mode) == 0o644

    @pytest.mark.parametrize("error", [None, errno.EPERM, errno.ENOTSUP])
    def test_file_system_without_modes(self, path, monkeypatch, caplog, error):
        """An SMB share ignores the change or refuses it. The config is saved all the same."""
        path.chmod(0o644)

        def chmod(*args, **kwargs):
            if error:
                raise OSError(error, os.strerror(error))

        monkeypatch.setattr(os, "chmod", chmod)
        with caplog.at_level("INFO"):
            config_utils.update_config(path, set_port(1884))
        assert yaml.safe_load(path.read_text())["mqtt"]["port"] == 1884
        assert "only its owner" not in caplog.text

    def test_mode_comes_back_if_the_app_would_lose_access(self, path, monkeypatch):
        path.chmod(0o644)
        real = os.access
        private = lambda: stat.S_IMODE(path.stat().st_mode) == 0o600  # noqa: E731
        monkeypatch.setattr(os, "access", lambda p, mode: real(p, mode) and not private())
        config_utils.update_config(path, set_port(1884))
        assert stat.S_IMODE(path.stat().st_mode) == 0o644
        assert yaml.safe_load(path.read_text())["mqtt"]["port"] == 1884

    def test_other_owner_is_kept_by_writing_in_place(self, path, monkeypatch):
        """Only root can give a file away."""
        inode, real = path.stat().st_ino, os.stat

        def other_owner(target, **kwargs):
            info = real(target, **kwargs)
            if Path(target) != path:
                return info
            return os.stat_result(list(info)[:4] + [info.st_uid + 1] + list(info)[5:])

        monkeypatch.setattr(os, "stat", other_owner)
        config_utils.update_config(path, set_port(1884))
        monkeypatch.undo()
        assert path.stat().st_ino == inode
        assert yaml.safe_load(path.read_text())["mqtt"]["port"] == 1884
        assert names(path) == ["config.yaml"]

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can write everything")
    def test_read_only_file_is_refused(self, path):
        path.chmod(0o444)
        with pytest.raises(PermissionError):
            config_utils.update_config(path, set_port(1884))
        assert path.read_text() == CONFIG

    def test_new_file(self, tmp_path):
        config_utils.save_config(config_utils.load_config_string(CONFIG), tmp_path / "new.yaml")
        assert "# the digits" in (tmp_path / "new.yaml").read_text()
        assert stat.S_IMODE((tmp_path / "new.yaml").stat().st_mode) == 0o600


class TestWritingInPlace:
    def test_bind_mount(self, path, bind_mount):
        inode = path.stat().st_ino
        config_utils.update_config(path, set_port(1884))
        assert path.stat().st_ino == inode
        text = path.read_text()
        assert yaml.safe_load(text)["mqtt"]["port"] == 1884
        assert "# top comment" in text and "# the digits" in text
        assert names(path) == ["config.yaml"]

    def test_shorter_content(self, path, bind_mount):
        config_utils.update_config(path, lambda config: config.pop("images"))
        assert set(yaml.safe_load(path.read_text())) == {"mqtt", "inference"}

    def test_full_disk_for_the_backup(self, path, bind_mount, monkeypatch):
        """Write 1 is the temporary file, 2 the backup."""
        fail_after(monkeypatch, "write", 2)
        with pytest.raises(OSError, match="No space left"):
            config_utils.update_config(path, set_port(1884))
        assert path.read_text() == CONFIG
        assert names(path) == ["config.yaml"]

    @pytest.mark.parametrize("step", range(1, 5))
    def test_error_is_undone(self, path, bind_mount, monkeypatch, step):
        fail_after(monkeypatch, "pwrite", step) if step < 4 else fail_after(monkeypatch, "ftruncate", 1)
        with pytest.raises(OSError, match="No space left"):
            config_utils.update_config(path, set_port(1884))
        assert path.read_text() == CONFIG
        assert names(path) == ["config.yaml"]

    @pytest.mark.parametrize("function, count", [("pwrite", 3), ("fsync", 6), ("ftruncate", 1)])
    def test_crash_at_every_step(self, path, bind_mount, monkeypatch, function, count):
        """Nothing after the crash runs, also no cleanup. The next start finds the old or the new config."""

        class Crash(BaseException):
            pass

        for number in range(1, count + 1):
            path.write_text(CONFIG)
            real, calls, crashed = getattr(os, function), [], []

            def call(*args):
                calls.append(args)
                if len(calls) == number:
                    crashed.append(True)
                if crashed:
                    raise Crash
                return real(*args)

            with monkeypatch.context() as patch:
                patch.setattr(os, function, call)
                with pytest.raises(Crash):
                    config_utils.update_config(path, set_port(1884))
            assert config_utils.load_config(path)["mqtt"]["port"] in (1883, 1884), number
            assert yaml.safe_load(path.read_text())["mqtt"]["password"] == "S3cret#pw"
            assert ".config.yaml.backup" not in names(path)

    @pytest.mark.parametrize("left", [b"", b"\0 top comm"])
    def test_interrupted_write_is_restored(self, path, left):
        (path.parent / ".config.yaml.backup").write_text(CONFIG)
        path.write_bytes(left)
        assert config_utils.load_runtime_config(path)["mqtt"]["port"] == 1883
        assert path.read_text() == CONFIG
        assert names(path) == ["config.yaml"]

    def test_edit_by_hand_wins_over_an_old_backup(self, path):
        (path.parent / ".config.yaml.backup").write_text("old: true\n")
        assert config_utils.load_config(path)["mqtt"]["port"] == 1883
        assert names(path) == ["config.yaml"]

    @pytest.mark.parametrize("mode", [0o600, 0o644])
    def test_backup_is_as_private_as_the_config(self, path, bind_mount, monkeypatch, mode):
        path.chmod(mode)
        modes, real = [], os.pwrite

        def look(*args):
            modes.append(stat.S_IMODE((path.parent / ".config.yaml.backup").stat().st_mode))
            return real(*args)

        monkeypatch.setattr(os, "pwrite", look)
        config_utils.update_config(path, set_port(1884))
        assert set(modes) == {0o600} == {stat.S_IMODE(path.stat().st_mode)}

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can write everything")
    def test_directory_not_writable(self, path, caplog):
        path.parent.chmod(0o555)
        try:
            config_utils.update_config(path, set_port(1884))
        finally:
            path.parent.chmod(0o755)
        assert yaml.safe_load(path.read_text())["mqtt"]["port"] == 1884
        assert "without a backup" in caplog.text


class TestConcurrentSaves:
    def test_20_parallel_changes(self, path):
        barrier = threading.Barrier(20)

        def change(i):
            barrier.wait()
            config_utils.update_config(path, lambda config: config["mqtt"].update({f"key_{i}": i}))

        with ThreadPoolExecutor(20) as pool:
            list(pool.map(change, range(20)))
        text = path.read_text()
        assert {f"key_{i}" for i in range(20)} <= set(yaml.safe_load(text)["mqtt"])
        assert "# top comment" in text

    def test_routes_keep_both_changes_and_the_order(self, test_client, mock_service, tmp_path):
        """20 requests at once: the file has all changes, and the last applied config is the one in the file."""
        path = tmp_path / "config.yaml"
        applied = []

        def reload_config(config):
            applied.append(config)
            mock_service.config = config
            return {}

        mock_service.reload_config.side_effect = reload_config

        async def run():
            transport = httpx.ASGITransport(app_module.app)
            cookies = {cookie.name: cookie.value for cookie in test_client.cookies.jar}
            headers = {k: v for k, v in test_client.headers.items() if k.lower() not in ("host", "user-agent")}
            async with httpx.AsyncClient(
                transport=transport, base_url=str(test_client.base_url), cookies=cookies, headers=headers
            ) as client:
                requests = []
                for i in range(5):
                    requests += [
                        client.post("/api/roi/rotation", json={"rotation": i + 1}),
                        client.post("/api/roi/fisheye", json={"fisheye_correction": 0.1}),
                        client.post("/api/config/arrows-mode", json={"mode": "opencv"}),
                        client.post("/api/mqtt/config", json={"trigger": {"cyclic_interval": 100 + i}}),
                    ]
                return await asyncio.gather(*requests)

        answers = asyncio.run(run())
        assert [a.status_code for a in answers] == [200] * 20
        saved = yaml.safe_load(path.read_text())
        assert saved["detection"]["fisheye_correction"] == 0.1 and saved["detection"]["rotation"]
        assert saved["inference"]["arrows_mode"] == "opencv" and saved["trigger"]["cyclic_interval"] >= 100
        assert mock_service.config == config_utils.load_runtime_config(path)
        assert len(applied) == 20

    def test_cancelled_request_is_still_applied(self, path, monkeypatch):
        """The browser went away while the file was written: file and running service must not differ."""
        from watermeter import config_changes

        monkeypatch.chdir(path.parent)
        writing, go_on, applied = threading.Event(), threading.Event(), []

        def change(config_path):
            writing.set()
            assert go_on.wait(10)
            config_utils.update_config(config_path, set_port(1884))

        async def run():
            request = asyncio.create_task(config_changes.change_config(change, applied.append))
            assert await asyncio.to_thread(writing.wait, 10)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            go_on.set()
            await config_changes.change_config(lambda config_path: None, lambda config: None)

        asyncio.run(run())
        assert [config["mqtt"]["port"] for config in applied] == [1884]

    def test_broker_changed_between_check_and_write(self, test_client, mock_service, tmp_path, monkeypatch):
        """The stored password must not reach a broker that another save set in the meantime."""
        path = tmp_path / "config.yaml"
        path.write_text(CONFIG)
        mock_service.reload_config.return_value = {}
        content = test_client.get("/api/config").json()["content"].replace("0.6", "0.7")
        import watermeter.routes.config as config_module

        async def other_save(src):
            path.write_text(CONFIG.replace("broker.example", "other.example"))

        monkeypatch.setattr(config_module, "save_error", other_save)
        content = content.replace("images:\n", "images:\n  src: http://cam.example/a.jpg\n")
        response = test_client.post("/api/config/save", json={"content": content})
        assert response.status_code in (400, 409)
        assert "S3cret" not in response.text
        assert yaml.safe_load(path.read_text())["mqtt"]["broker"] == "other.example"

    def test_camera_changed_between_check_and_write(self, test_client, mock_service, tmp_path, monkeypatch):
        """The address that is written is the one that was checked."""
        path = tmp_path / "config.yaml"
        camera = "images:\n  src: http://u:{}@cam.example/a.jpg\n"
        path.write_text(CONFIG.replace("images:\n", camera.format("first")))
        content = test_client.get("/api/config").json()["content"]
        import watermeter.routes.config as config_module

        async def other_save(src):
            path.write_text(CONFIG.replace("images:\n", camera.format("second")))

        monkeypatch.setattr(config_module, "save_error", other_save)
        response = test_client.post("/api/config/save", json={"content": content})
        assert response.status_code == 409
        assert "u:second@" in path.read_text()
        mock_service.reload_config.assert_not_called()

    def test_error_reaches_the_page(self, test_client, mock_service, tmp_path, monkeypatch):
        before = (tmp_path / "config.yaml").read_text()
        fail_after(monkeypatch, "write", 1)
        response = test_client.post("/api/config/arrows-mode", json={"mode": "opencv"})
        assert response.status_code == 500
        assert "No space left" in response.json()["message"]
        assert (tmp_path / "config.yaml").read_text() == before
        mock_service.reload_config.assert_not_called()


def test_no_other_reader_or_writer_in_the_package():
    """Everything goes through config_utils: it has the lock, the atomic write and the resolved references."""
    found = []
    for file in sorted(PACKAGE.rglob("*.py")):
        if file.name in ("config_utils.py", "config_store.py"):
            continue
        for node in ast.walk(ast.parse(file.read_text())):
            if not isinstance(node, ast.Call):
                continue
            call = ast.unparse(node)
            name = ast.unparse(node.func)
            raw_yaml = re.fullmatch(r"_?yaml\.\w+|(\w+\.)?get_yaml|(\w+\.)?save_config|config_store\.\w+", name)
            raw_file = re.search(r"config\.yaml|config_path", call) and re.search(
                r"(^|\.)(open|write_text|write_bytes|read_text|read_bytes|replace|rename|copy\w*)$", name
            )
            if raw_yaml or raw_file:
                found.append(f"{file.name}:{node.lineno} {call[:80]}")
    assert found == []


class TestStaleEditor:
    @pytest.fixture
    def editor(self, test_client, mock_service, tmp_path):
        mock_service.reload_config.return_value = {}
        (tmp_path / "config.yaml").write_text(CONFIG)
        return test_client.get("/api/config").json()

    def save(self, test_client, editor, **extra):
        body = {"content": editor["content"].replace("0.6", "0.7"), "version": editor["version"], **extra}
        return test_client.post("/api/config/save", json=body)

    def test_unchanged_file(self, test_client, editor):
        """The answer has the new version, so the same tab can save again."""
        first = self.save(test_client, editor)
        assert first.status_code == 200
        assert self.save(test_client, {**editor, "version": first.json()["version"]}).status_code == 200
        assert self.save(test_client, editor).status_code == 409

    def test_change_in_another_tab(self, test_client, mock_service, editor, tmp_path):
        assert test_client.post("/api/config/arrows-mode", json={"mode": "opencv"}).status_code == 200
        mock_service.reload_config.reset_mock()
        before = (tmp_path / "config.yaml").read_text()
        response = self.save(test_client, editor)
        assert response.status_code == 409
        assert response.json()["conflict"] is True and "Reload" in response.json()["message"]
        assert (tmp_path / "config.yaml").read_text() == before
        mock_service.reload_config.assert_not_called()

    def test_change_while_the_camera_address_is_checked(self, test_client, editor, tmp_path, monkeypatch):
        import watermeter.routes.config as config_module

        async def other_save(src):
            config_utils.update_config(tmp_path / "config.yaml", set_port(1999))

        monkeypatch.setattr(config_module, "save_error", other_save)
        editor["content"] = editor["content"].replace("images:\n", "images:\n  src: http://cam.example/a\n")
        assert self.save(test_client, editor).status_code == 409
        assert yaml.safe_load((tmp_path / "config.yaml").read_text())["mqtt"]["port"] == 1999

    def test_scripts_without_a_version(self, test_client, editor):
        assert self.save(test_client, editor, version=None).status_code == 200

    def test_version_is_no_oracle_for_the_password(self, test_client, editor, tmp_path):
        """The client knows everything but the password, and can save guesses."""
        path = tmp_path / "config.yaml"
        import hashlib

        assert editor["version"] not in {
            f(data).hexdigest() for f in (hashlib.sha256, hashlib.sha1, hashlib.md5) for data in (path.read_bytes(),)
        }
        guess = editor["content"].replace(config_utils.SECRET_PLACEHOLDER, "S3cret#pw")
        response = test_client.post("/api/config/save", json={"content": guess})
        assert response.status_code == 200 and path.read_text() == CONFIG  # the right guess
        assert response.json()["version"] != editor["version"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_editor_keeps_the_text_after_a_conflict():
    result = subprocess.run(
        ["node", "tests/unit/js/config_conflict_check.js", "watermeter/static/config-editor.js"],
        cwd=PACKAGE.parent,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_mqtt_page_shows_the_defaults_of_the_service():
    script = (PACKAGE / "static" / "mqtt-config.js").read_text()
    assert re.search(r"DEFAULT_CYCLIC_INTERVAL = (\d+);", script).group(1) == str(DEFAULT_CYCLIC_INTERVAL_S)
    assert "cyclic_interval : 60" not in script
    default = trigger_settings({})[0]
    assert re.search(r"DEFAULT_TRIGGER_MODE = '(\w+)';", script).group(1) == default
    assert "|| 'cyclic'" not in script
