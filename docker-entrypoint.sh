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

# Initialize config directory if empty
if [ ! -f /config/config.yaml ]; then
    echo "No config found, copying defaults..."
    cp /config_default/config.yaml /config/config.yaml
fi
chown watermeter:watermeter /config/config.yaml 2>/dev/null || true
echo "OK config"

# Symlink config to /app for application to use
ln -sf /config/config.yaml /app/config.yaml

# docker-set-model.py below runs as watermeter: it imports code from /app, which that user can change. Root must not
# execute it.

# Copy default digits model if models directory is empty
if [ -z "$(ls -A /app/models/digits 2>/dev/null)" ]; then
    MODEL_NAME=$(basename /app/digits/selected/*.xml .xml)
    # Update config first, and install the model only if that worked: otherwise the next start tries again
    if ! ls /app/digits/selected/*.xml >/dev/null 2>&1; then
        echo "INFO: No default digits model shipped. Train or import a model via the Training page."
    elif gosu watermeter python3 /docker-set-model.py digits_model "/app/models/digits/${MODEL_NAME}/${MODEL_NAME}.xml" /config/config.yaml; then
        mkdir -p "/app/models/digits/${MODEL_NAME}"
        cp /app/digits/selected/* "/app/models/digits/${MODEL_NAME}/"

        # Create metadata if not already shipped with model
        if [ ! -f "/app/models/digits/${MODEL_NAME}/metadata.json" ]; then
            cat > "/app/models/digits/${MODEL_NAME}/metadata.json" <<EOF
{
  "model_type": "digits",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "notes": "Default model (shipped with container)",
  "classes": ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "NAN"],
  "resolution": 128
}
EOF
        fi

        echo "OK digits model: ${MODEL_NAME}"
    fi
else
    echo "OK digits models (existing)"
fi

# Copy default arrows model if models directory is empty
if [ -z "$(ls -A /app/models/arrows 2>/dev/null)" ]; then
    MODEL_NAME=$(basename /app/arrows/selected/*.xml .xml)
    # Update config first, and install the model only if that worked: otherwise the next start tries again
    if ! ls /app/arrows/selected/*.xml >/dev/null 2>&1; then
        echo "INFO: No default arrows model shipped. Train or import a model via the Training page."
    elif gosu watermeter python3 /docker-set-model.py arrows_model "/app/models/arrows/${MODEL_NAME}/${MODEL_NAME}.xml" /config/config.yaml; then
        mkdir -p "/app/models/arrows/${MODEL_NAME}"
        cp /app/arrows/selected/* "/app/models/arrows/${MODEL_NAME}/"

        # Create metadata if not already shipped with model
        if [ ! -f "/app/models/arrows/${MODEL_NAME}/metadata.json" ]; then
            cat > "/app/models/arrows/${MODEL_NAME}/metadata.json" <<EOF
{
  "model_type": "arrows",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "notes": "Default model (shipped with container)",
  "classes": ["0.0", "1.0", "2.0", "3.0", "4.0", "5.0", "6.0", "7.0", "8.0", "9.0"],
  "resolution": 128
}
EOF
        fi

        echo "OK arrows model: ${MODEL_NAME}"
    fi
else
    echo "OK arrows models (existing)"
fi

# Fix ownership after all copies (entrypoint runs as root, files need to be owned by watermeter)
chown -R watermeter:watermeter /app/models /config /data 2>/dev/null || true

echo "=== Starting application ==="
cd /app

# No core dumps: they take several GB and can contain passwords. The limit is 1 byte, not 0, because the kernel gives
# exactly 1 a special meaning: it also skips a crash handler of the host (a core_pattern that starts with "|"), which
# ignores a limit of 0. If the container was started with a hard limit of 0, it cannot be raised, and 0 has to do.
prlimit --pid $$ --core=1:1 2>/dev/null || ulimit -c 0

exec gosu watermeter "$@"
