"""The runtime of the container: entrypoint, health check, log limits, restart policy, and the same versions everywhere."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "docker-check-cpu.sh"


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
