"""The runtime of the container: entrypoint, health check, log limits, restart policy, and the same versions everywhere."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from watermeter import config_store

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "docker-check-cpu.sh"
SET_MODEL = ROOT / "docker-set-model.py"


def run_check(tmp_path, content):
    cpuinfo = tmp_path / "cpuinfo"
    if content is not None:
        cpuinfo.write_text(content)
    return subprocess.run(["bash", str(CHECK), str(cpuinfo)], capture_output=True, text=True, timeout=10)


def cores(flags, model="Test CPU", count=2):
    return "".join(
        f"processor\t: {i}\nmodel name\t: {model}\nflags\t\t: {flags}\nbogomips\t: 1\n\n" for i in range(count)
    )


@pytest.mark.parametrize("flags", ["fpu avx avx2 bmi1", "avx2 fpu", "fpu avx2", "avx2"])
def test_cpu_with_avx2_passes_silently(tmp_path, flags):
    result = run_check(tmp_path, cores(flags))
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("flags", ["fpu sse4_2", "fpu avx", "fpu avx2x avx2_vnni xavx2 avx512f", ""])
def test_cpu_without_avx2_is_refused_with_the_reason(tmp_path, flags):
    result = run_check(tmp_path, cores(flags, model="avx2 in the name"))
    assert result.returncode == 1
    assert "AVX2" in result.stderr
    assert "not supported" in result.stderr


@pytest.mark.parametrize("content", [None, "", "processor\t: 0\nFeatures\t: fp asimd\n"])
def test_unknown_cpu_starts_with_a_warning(tmp_path, content):
    result = run_check(tmp_path, content)
    assert result.returncode == 0
    assert "WARNING" in result.stderr
    assert "AVX2" in result.stderr


def test_entrypoint_checks_the_real_cpu_before_anything_else():
    lines = (ROOT / "docker-entrypoint.sh").read_text().splitlines()
    code = [line for line in lines if line.strip() and not line.startswith("#")]
    assert code[0] == "set -e"
    assert code[1].startswith("echo ")
    assert code[2] == "/docker-check-cpu.sh /proc/cpuinfo"


def test_openvino_version_is_the_same_everywhere():
    image = re.search(r"^FROM openvino/\w+:(\d+)\.(\d+)\.(\d+)$", (ROOT / "Dockerfile").read_text(), re.M)
    assert image, "the base image must be pinned to a full version"
    year, minor, patch = map(int, image.groups())
    expected = f"openvino>={year}.{minor}.{patch},<{year}.{minor + 1}.0"
    for name in ("requirements.txt", ".github/workflows/ci.yml", ".gitea/workflows/ci.yml"):
        assert re.findall(r"openvino>=[\d.]+,<[\d.]+", (ROOT / name).read_text()) == [expected], name


def test_torch_range_is_the_same_everywhere():
    """An open range would install a PyTorch without torch.jit.trace, which breaks the export after a training."""
    for name in ("Dockerfile", "requirements.txt", ".github/workflows/ci.yml", ".gitea/workflows/ci.yml"):
        assert re.findall(r"\btorch[><=][^\s\"]*", (ROOT / name).read_text()) == ["torch>=2.1.0,<2.16.0"], name


def test_pillow_is_new_enough_everywhere():
    """Versions before 13.0.0 have known vulnerabilities, some in the decoders that open images of a dataset."""
    for name in ("requirements.txt", "requirements-docker.txt"):
        assert re.findall(r"^Pillow([><=][^\s#]*)", (ROOT / name).read_text(), re.M) == [">=13.0.0,<14.0.0"], name


@pytest.mark.skipif(shutil.which("prlimit") is None, reason="needs prlimit from util-linux")
@pytest.mark.parametrize(
    "before,after",
    [
        ("true", "1 1"),  # the limits of the host, normally no limit
        ("ulimit -Sc 0", "1 1"),
        ("ulimit -c 0", "0 0"),  # cannot be raised again without extra rights; must not stop the start
    ],
)
def test_entrypoint_disables_core_dumps(before, after):
    if after == "0 0" and os.geteuid() == 0:
        pytest.skip("root may raise the hard limit")
    lines = (ROOT / "docker-entrypoint.sh").read_text().splitlines()
    limit = next(i for i, line in enumerate(lines) if line.startswith("prlimit "))
    start = next(i for i, line in enumerate(lines) if line.startswith("exec gosu "))
    assert limit < start
    script = f"{before}\nset -e\n{lines[limit]}\nawk '/core file/ {{print $5, $6}}' /proc/self/limits"
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)
    assert (result.returncode, result.stdout.strip()) == (0, after), result.stderr


def test_health_check_is_defined_only_in_the_image():
    """Two definitions would drift apart; an old compose file may still have its own."""
    assert re.findall(r"^HEALTHCHECK .*", (ROOT / "Dockerfile").read_text(), re.M)
    service = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["watermeter"]
    assert "healthcheck" not in service


def test_compose_limits_the_logs_and_has_no_memory_limit():
    """A memory limit by default could stop trainings that work today, so it is only documented."""
    service = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["watermeter"]
    assert service["logging"] == {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
    assert service["restart"] == "unless-stopped"
    assert not {"mem_limit", "deploy"} & set(service)


def run_debug_sh(tmp_path, *args, state="running 0"):
    """Run a copy of debug.sh with a fake docker, and return the result and the docker calls."""
    shutil.copy(ROOT / "debug.sh", tmp_path)
    fakes = tmp_path / "bin"
    fakes.mkdir()
    (fakes / "docker").write_text(
        f'#!/bin/bash\necho "$*" >> "{tmp_path}/calls"\n[ "$1" = container ] && exit 1\n'
        f'[ "$1" = inspect ] && echo "{state}"\nexit 0\n'
    )
    (fakes / "curl").write_text("#!/bin/bash\nexit 0\n")
    for fake in fakes.iterdir():
        fake.chmod(0o755)
    env = {"PATH": f"{fakes}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    result = subprocess.run(
        ["bash", "debug.sh", *args], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20
    )
    return result, (tmp_path / "calls").read_text().splitlines()


def test_debug_container_restarts_only_in_the_background(tmp_path):
    for name, args in (("detached", ["--detach"]), ("foreground", [])):
        work = tmp_path / name
        work.mkdir()
        result, calls = run_debug_sh(work, *args)
        assert result.returncode == 0, result.stderr
        (run,) = [call for call in calls if call.startswith("run ")]
        assert ("--restart unless-stopped" in run) == bool(args)
        assert ("--rm" in run) != bool(args), "docker refuses --rm together with a restart policy"


@pytest.mark.parametrize("state", ["restarting 3", "running 1", "exited 0"])
def test_debug_script_stops_a_container_that_fails_at_the_start(tmp_path, state):
    result, calls = run_debug_sh(tmp_path, "--detach", state=state)
    assert result.returncode == 1
    assert "exited unexpectedly" in result.stdout
    assert "stop watermeter-dashboard-debug" in calls


CONFIG = """# my notes: ü
inference:
  # digits_model: "/commented.xml"
  digits_model: {}  # keep this
  arrows_model: "/a.xml"
"""
NEW_PATH = "/app/models/digits/a_much_longer_name/a_much_longer_name.xml"


def set_model(config):
    command = [sys.executable, str(SET_MODEL), "digits_model", NEW_PATH, str(config)]
    return subprocess.run(
        command, capture_output=True, text=True, timeout=20, env={**os.environ, "PYTHONPATH": str(ROOT)}
    )


@pytest.fixture
def config_file(tmp_path):
    config = tmp_path / "mount" / "config.yaml"
    config.parent.mkdir()
    config.write_text(CONFIG.format('"/old.xml"'))
    config.chmod(0o640)
    yield config
    config.parent.chmod(0o755)


@pytest.mark.parametrize("old", ['"/old.xml"', "'/old # 1.xml'", "/old.xml", "''", ""])
def test_model_path_is_written_and_the_rest_is_kept(config_file, old):
    config_file.write_text(CONFIG.format(old))
    result = set_model(config_file)
    assert (result.returncode, result.stderr) == (0, "")
    space = "" if old else " "  # an empty value has one space more in front of the comment
    assert config_file.read_text() == CONFIG.format(f'"{NEW_PATH}"{space}')
    assert config_file.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in config_file.parent.iterdir()] == ["config.yaml"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write into a read-only directory")
def test_model_path_is_written_in_place_if_the_file_cannot_be_replaced(config_file):
    inode = config_file.stat().st_ino
    config_file.parent.chmod(0o555)
    assert set_model(config_file).returncode == 0
    assert config_file.read_text() == CONFIG.format(f'"{NEW_PATH}"')
    assert config_file.stat().st_ino == inode


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write to a read-only file")
def test_read_only_config_is_reported_and_unchanged(config_file):
    config_file.chmod(0o440)
    result = set_model(config_file)
    assert result.returncode == 1
    assert "read-only" in result.stderr and NEW_PATH in result.stderr and "Traceback" not in result.stderr
    assert config_file.read_text() == CONFIG.format('"/old.xml"')


def test_interrupted_write_is_undone_first(config_file):
    config_store._backup_path(config_file).write_bytes(config_file.read_bytes())
    config_file.write_bytes(b"\0half a file")
    assert set_model(config_file).returncode == 0
    assert config_file.read_text() == CONFIG.format(f'"{NEW_PATH}"')


def test_first_start_setup_goes_on_after_a_failure_and_never_runs_as_root():
    init = (ROOT / "docker-init.sh").read_text()
    assert "sed -i" not in init
    assert re.search(r"^    python3 /docker-set-model\.py .* \|\| return 0$", init, re.M)

    entrypoint = (ROOT / "docker-entrypoint.sh").read_text()
    assert re.search(r"^gosu watermeter /docker-init\.sh$", entrypoint, re.M)
    # What the service user can change is neither run nor written by root
    assert not re.search(r"^\s*(python3|cp|mkdir|ln|cat|sed) ", entrypoint, re.M)


def test_first_config_is_private(tmp_path):
    """The step of docker-init.sh that copies the shipped config, with paths of the test."""
    init = (ROOT / "docker-init.sh").read_text()
    step = re.search(r"^if \[ ! -f /config/config\.yaml.*?^fi$", init, re.M | re.S)[0]
    (tmp_path / "config_default").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "config_default/config.yaml").write_text("a: 1\n")
    (tmp_path / "config_default/config.yaml").chmod(0o644)
    script = "umask 022\n" + re.sub(r"(?<= )/config", f"{tmp_path}/config", step)
    subprocess.run(["bash", "-e", "-c", script], check=True, timeout=20)
    assert (tmp_path / "config/config.yaml").read_text() == "a: 1\n"
    assert (tmp_path / "config/config.yaml").stat().st_mode & 0o777 == 0o600


def test_debug_container_mounts_the_model_cache_where_the_app_looks(tmp_path):
    cache = re.search(r"^ENV HF_HOME=(\S+)$", (ROOT / "Dockerfile").read_text(), re.M)[1]
    result, calls = run_debug_sh(tmp_path, "--detach")
    assert result.returncode == 0, result.stderr
    assert f"-v {tmp_path}/.cache/huggingface:{cache} " in next(call for call in calls if call.startswith("run "))
    assert (tmp_path / ".cache/huggingface").is_dir()
