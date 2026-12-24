#!/bin/bash
set -e

# Debug build & run script for local development.
# Maps to host port 8002 (not 8001) so it can run alongside production.

# Parse flags
PURGE_MODELS=0
DETACH=0
for arg in "$@"; do
    case "$arg" in
        --purge-models) PURGE_MODELS=1 ;;
        --detach) DETACH=1 ;;
        *) echo "Unknown option: $arg"; echo "Usage: $0 [--detach] [--purge-models]"; exit 1 ;;
    esac
done

# Read the variables this script uses from .env. A value from the shell wins, as with docker compose.
ENV_NAMES=(HF_TOKEN WATERMETER_ADMIN_PASSWORD WATERMETER_SETUP_TOKEN_REQUIRED)
if [ -f .env ]; then
    source scripts/dotenv.sh
    dotenv_export .env HF_HOME "${ENV_NAMES[@]}"
fi
# Pass them by name only: docker takes the value from the environment, so it never shows up in the process list.
ENV_FLAGS=()
for name in "${ENV_NAMES[@]}"; do
    if [ -n "${!name:-}" ]; then
        export "${name?}"
        ENV_FLAGS+=(-e "$name")
    fi
done

echo "Building watermeter-dashboard image..."
docker build . -t watermeter-dashboard

echo "Creating local directories for volumes..."
mkdir -p ./config_debug ./data_debug ./models_debug
# Docker would create a missing directory as root, and the app could not write its downloads there
mkdir -p "${HF_HOME:-$HOME/.cache/huggingface}"

if [[ $PURGE_MODELS -eq 1 ]]; then
    echo "Purging models directory (--purge-models)..."
    rm -rf ./models_debug/*
fi

# rm -rf ./config_debug/*

CONTAINER_NAME="watermeter-dashboard-debug"

# Only a hint: the debug instance may be the one that feeds Home Assistant.
DEBUG_CONFIG=./config_debug/config.yaml
if [ -f "$DEBUG_CONFIG" ] && ! grep -Eq '^[[:space:]]+device_id:[[:space:]]*[^#[:space:]]' "$DEBUG_CONFIG" &&
    sed -n '/^homeassistant:/,/^[a-z]/p' "$DEBUG_CONFIG" | grep -Eq '^[[:space:]]+enabled:[[:space:]]*true'; then
    echo "NOTE: this instance publishes to Home Assistant with the default identity (watermeter_ai). If another"
    echo "      instance uses the same broker, set mqtt.client_id, homeassistant.publish_topic and"
    echo "      homeassistant.device_id in $DEBUG_CONFIG (see 'Second instance' in README.md)."
fi

# Stop and remove existing container if it exists
if docker container inspect "$CONTAINER_NAME" &>/dev/null; then
  echo "Stopping and removing existing container '$CONTAINER_NAME'..."
  docker rm -f "$CONTAINER_NAME"
fi

# Auth: WATERMETER_ADMIN_PASSWORD (from the shell or .env) seeds the admin password only
# while data_debug/auth.json does not exist; afterwards the stored password wins.
echo "Starting container..."

# Check if GPU device exists
DRI_DEVICE="/dev/dri/renderD128"
DRI_FLAGS=""
if [[ -e "$DRI_DEVICE" ]]; then
  echo "GPU device found, enabling hardware acceleration..."
  DRI_FLAGS="--device $DRI_DEVICE:$DRI_DEVICE --group-add=$(stat -c "%g" $DRI_DEVICE)"
else
  echo "No GPU device found, running in CPU-only mode..."
fi

if [[ $DETACH -eq 1 ]]; then
  # Detached mode - run in background and wait for health. It comes back after a crash or a reboot of the host.
  docker run -d \
    --name "$CONTAINER_NAME" \
    --restart unless-stopped \
    $DRI_FLAGS \
    -p 8002:8001 \
    -e PUID=$(id -u) -e PGID=$(id -g) \
    -v $(pwd)/config_debug:/config \
    -v $(pwd)/data_debug:/data \
    -v $(pwd)/models_debug:/app/models \
    -v ./arrows/:/training/arrows \
    -v ./digits/:/training/digits \
    -v ${HF_HOME:-$HOME/.cache/huggingface}:/app/.cache/huggingface \
    "${ENV_FLAGS[@]}" \
    watermeter-dashboard

  echo "Waiting for container to become ready..."
  for i in $(seq 1 60); do
    # Check if the container is still running. The restart policy starts a failing one again and again: stop it.
    if [ "$(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$CONTAINER_NAME")" != "running 0" ]; then
      echo "ERROR: Container exited unexpectedly"
      docker stop "$CONTAINER_NAME" >/dev/null
      docker logs "$CONTAINER_NAME" --tail 20
      exit 1
    fi
    # Check if app responds on HTTP (/health is open without a login)
    if curl -sf http://localhost:8002/health >/dev/null 2>&1; then
      echo "Container is ready on http://localhost:8002"
      exit 0
    fi
    sleep 2
  done
  echo "ERROR: Container did not become ready within 120s"
  docker logs "$CONTAINER_NAME" --tail 20
  exit 1
else
  # Interactive mode - run in foreground
  docker run -it --rm \
    --name "$CONTAINER_NAME" \
    $DRI_FLAGS \
    -p 8002:8001 \
    -e PUID=$(id -u) -e PGID=$(id -g) \
    -v $(pwd)/config_debug:/config \
    -v $(pwd)/data_debug:/data \
    -v $(pwd)/models_debug:/app/models \
    -v ./arrows/:/training/arrows \
    -v ./digits/:/training/digits \
    -v ${HF_HOME:-$HOME/.cache/huggingface}:/app/.cache/huggingface \
    "${ENV_FLAGS[@]}" \
    watermeter-dashboard
fi
