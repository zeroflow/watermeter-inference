"""The runtime of the container: the CPU check of the entrypoint, and the same OpenVINO and PyTorch versions everywhere."""

import re
import subprocess
from pathlib import Path

import pytest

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
