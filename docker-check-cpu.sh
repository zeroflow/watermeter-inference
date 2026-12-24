#!/bin/bash
# Check that the CPU has AVX2, which OpenVINO 2026 needs. Without it the library may crash when it is loaded.
# Usage: docker-check-cpu.sh <path to cpuinfo>
# Exit 0: AVX2 found, or the file does not say (warning). Exit 1: this CPU is not supported.
set -u

CPUINFO="${1:?usage: docker-check-cpu.sh <path to cpuinfo>}"

if ! grep -Eq '^flags[[:space:]]*:' "$CPUINFO" 2>/dev/null; then
    echo "WARNING: Could not read the CPU features. This image needs a CPU with AVX2; continuing without the check." >&2
    exit 0
fi

# The whole word in a flags line, so that neither the model name nor a longer feature name matches.
if grep -Eq '^flags[[:space:]]*:(.*[[:space:]])?avx2([[:space:]]|$)' "$CPUINFO"; then
    exit 0
fi

cat >&2 <<'EOF'
ERROR: This CPU is not supported: it does not have AVX2.
The AI runtime in this image (OpenVINO 2026) needs a CPU with the AVX2 instruction set.
In a virtual machine, the CPU type of the VM may hide AVX2. Set it to "host" and restart the VM.
The container stops here. Configuration, data and models were not changed.
EOF
exit 1
