#!/bin/bash
set -e

echo "=== Water Meter Dashboard Startup ==="

# Stop here on a CPU that cannot run OpenVINO, before any mounted file is touched and before Python starts.
/docker-check-cpu.sh /proc/cpuinfo

# Allow runtime UID/GID override via PUID/PGID environment variables.
# Default: 1000 (matches Dockerfile). Set to host user's UID/GID to avoid
# permission issues with bind-mounted volumes.
PUID=${PUID:-1000}
PGID=${PGID:-1000}
if [ "$PUID" != "1000" ] || [ "$PGID" != "1000" ]; then
    echo "Remapping watermeter user to UID=$PUID GID=$PGID..."
    groupmod -g "$PGID" watermeter 2>/dev/null || true
    usermod -u "$PUID" -g "$PGID" watermeter 2>/dev/null || true
fi

# Fix ownership of mounted volumes (may be owned by root from previous container runs)
chown -R watermeter:watermeter /app/models /training /config /data 2>/dev/null || true

# The cache of the pretrained weights can be a folder of the host that Docker created as root. Without this, every
# training fails. Files of other users stay as they are: the folder can be shared with other programs.
find /app/.cache -user root -exec chown -h watermeter:watermeter {} + 2>/dev/null || true

# Not as root, see the comment there
gosu watermeter /docker-init.sh

echo "=== Starting application ==="
cd /app

# No core dumps: they take several GB and can contain passwords. The limit is 1 byte, not 0, because the kernel gives
# exactly 1 a special meaning: it also skips a crash handler of the host (a core_pattern that starts with "|"), which
# ignores a limit of 0. If the container was started with a hard limit of 0, it cannot be raised, and 0 has to do.
prlimit --pid $$ --core=1:1 2>/dev/null || ulimit -c 0

exec gosu watermeter "$@"
