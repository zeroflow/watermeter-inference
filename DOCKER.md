# Docker Deployment Guide

## Directory Structure

```
/app                  - Application code (read-only)
  ├── watermeter/     - Python package
  │   ├── routes/     - FastAPI route modules
  │   ├── templates/  - Jinja2 HTML templates
  │   └── static/     - CSS/JS assets
  └── scripts/        - Utility scripts

/config               - User configuration (volume mount)
  └── config.yaml     - Active configuration

/config_default       - Default configuration templates
  └── config.yaml     - Default config (copied to /config if empty)

/data                 - Persistent data (volume mount)
  └── state.json      - Application state

/app/models           - Trained models (volume mount)
  ├── digits/         - Digit recognition models
  └── arrows/         - Arrow/dial recognition models

/training             - Training data (volume mount)
  ├── digits/         - Digit training images
  │   ├── input/      - Low-confidence captures
  │   └── ground_truth/ - Labeled training data
  └── arrows/         - Arrow training images
      ├── input/      - Low-confidence captures
      └── ground_truth/ - Labeled training data
```

## Requirements

- An x86-64 CPU with AVX2. OpenVINO 2026 in the image needs it, and there is no image for older CPUs.
  Check it on the Docker host; `0` means not supported:
  ```bash
  grep -c -w avx2 /proc/cpuinfo
  ```
- In a virtual machine, a CPU type that passes AVX2 on, for example `host` in Proxmox.
- About 1.1 GB to download and 3 to 4 GB of disk space for the image.

The image is based on `openvino/ubuntu24_runtime:2026.5.1` (Ubuntu 24.04, Python 3.12).

**Upgrading from an image with OpenVINO 2025:** no manual steps on a CPU with AVX2. Configuration, data
and trained models keep working.

## Quick Start

### Option 1: Using docker compose (Recommended)

Prebuilt images are published to `ghcr.io/zeroflow/watermeter-inference` (linux/amd64):
`dev` for the latest commit on `main`, `latest` and `X.Y.Z` for releases. There is no release yet.
Select a tag with `WATERMETER_TAG` in `.env` (default: `dev`).

```bash
# Pull the prebuilt image (or build locally: docker compose up -d --build)
docker compose pull

# Start the service
docker compose up -d

# View logs
docker compose logs -f

# Stop the service
docker compose down
```

### Option 2: Using debug.sh (Development)

```bash
# Build and run in interactive mode with local volumes
./debug.sh

# Build and run detached (maps to port 8002)
./debug.sh --detach
```

This creates local `./config_debug`, `./data_debug`, and `./models_debug` directories and
maps training data from `./digits/` and `./arrows/`.

### Option 3: Manual Docker run

```bash
# Build
docker build -t watermeter-dashboard .

# Create directories
mkdir -p ./config ./data ./models ./training/digits ./training/arrows

# Run (CPU only)
docker run -d \
  --name watermeter \
  --restart unless-stopped \
  -p 8001:8001 \
  -v $(pwd)/config:/config \
  -v $(pwd)/data:/data \
  -v $(pwd)/models:/app/models \
  -v $(pwd)/training/digits:/training/digits \
  -v $(pwd)/training/arrows:/training/arrows \
  watermeter-dashboard

# Optional: add Intel GPU acceleration
#   --device /dev/dri/renderD128:/dev/dri/renderD128 \
#   --group-add=$(stat -c "%g" /dev/dri/renderD128) \
```

Without `--restart unless-stopped` the readings stay off after a crash, a hanging recognition or a reboot of the
host, see [Restarts](#restarts). The compose file and `./debug.sh --detach` set it as well.

## Web UI Pages

- `/setup` — First-boot page where the admin password is chosen (only answers while no password is set)
- `/login` — Login page
- `/account` — Choose the theme, change the admin password (logs out every other session), log out
- `/` — Home (the reading, its camera images and its status)
- `/training` — Model training, benchmarking, and model management
- `/training/explore` — Browse labelled images, find wrong labels and near-duplicates
- `/label` — Label images by keypad or keyboard, with undo
- `/roi-config` — Camera, regions and MQTT, step by step
- `/calibration` — Calibrate the dials (in the navigation only with `arrows_mode: calibrated`, the setting of new installs)
- `/config-editor` — Settings, `config.yaml`, and correcting the reading

All pages except `/setup`, `/login` and `/health` need a login. The interactive API pages
are disabled.

## Configuration

On first start, the default configuration is automatically copied to `./config/config.yaml`.

Edit settings via the web UI at `/config-editor` — changes take effect immediately without
restarting the container.

If you edit `./config/config.yaml` directly on the host, restart the container to apply
the changes:

```bash
docker compose restart
```

Configurable settings include:
- MQTT broker settings
- AI-on-the-edge device IP
- Confidence thresholds
- Home Assistant integration
- Active model selection (also manageable through the `/training` UI)

Models are managed through the training UI at `/training`. The container ships a default
model that is installed automatically on first run if no models exist. Additional models
can be trained, imported, or switched via the training page.

## Data Persistence

Persistent data is stored in separate volume mounts:

**`./data/` directory:**
- `state.json` - Last reading and application state
- `state.json.damaged` - A state file that could not be read, kept until the next value is stored
- `metrics.json`, `failure_history.json`, `collection_counts.json` - Statistics. A damaged file
  is renamed to `<name>.damaged` and starts again; the renamed one can be deleted
- `auth.json` - Admin password hash and session secret (mode 600). Keep `/data` on a
  volume: without it the setup page returns after every container recreate.

**`./models/` directory:**
- `digits/` - Trained digit recognition models
- `arrows/` - Trained arrow recognition models

**`./training/` directory:**
- `digits/input/` - Auto-saved low-confidence digit captures
- `digits/ground_truth/` - Labeled digit training data
- `arrows/input/` - Auto-saved low-confidence arrow captures
- `arrows/ground_truth/` - Labeled arrow training data
- `digits/undo/`, `arrows/undo/` - Images of the last labelling step, so that it can be undone

**`hf_cache` named volume:**
- Hugging Face model weight cache (`/app/.cache/huggingface` inside container)
- Persists downloaded pretrained weights across container restarts
- Note: `docker compose down -v` will delete this volume — weights will need to be re-downloaded

## GPU Support (Optional)

By default, the container runs on **CPU only**. To enable Intel iGPU acceleration:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

**Prerequisites:**
- Intel integrated GPU with `/dev/dri/renderD128`
- Set `RENDER_GROUP` in `.env` if your render group differs from 44:
  ```bash
  # Find your render group
  stat -c "%g" /dev/dri/renderD128
  ```

## Environment Variables

Optional environment variables (set in `.env` or `docker-compose.yml`):

- `PUID` / `PGID` - Host user UID/GID for volume permission mapping (default: 1000)
- `LOG_LEVEL` - Logging verbosity: DEBUG, INFO, WARNING, ERROR (default: INFO)
- `HF_TOKEN` - Hugging Face API token (optional; required to download pretrained model
  weights from Hugging Face Hub during training). Get a token at
  https://huggingface.co/settings/tokens and set it in `.env`.
- `WATERMETER_ADMIN_PASSWORD` - Pre-seeds the admin password on startup (for example
  `change-me-to-a-long-password`, at least 8 characters). Used only while no password
  exists yet; ignored once `/data/auth.json` exists. If it cannot be used, the web UI
  answers 503 and the setup page stays closed; the container log names the reason.
- `WATERMETER_ADMIN_PASSWORD_FILE` - Path to a file (for example a Docker secret at
  `/run/secrets/watermeter_admin_password`) holding the seed password. Same seed-only rule.
- `WATERMETER_SETUP_TOKEN_REQUIRED` - Set to `1` to require a setup token on the setup
  page. The token is printed in the container log (`docker logs <container>`) and changes
  on every start.
- `WATERMETER_ALLOWED_ORIGINS` - Comma-separated extra origins accepted for state-changing
  browser requests, for a reverse proxy that rewrites the `Host` header (for example
  `https://meter.example.lan`).
- `FORWARDED_ALLOW_IPS` - Address of a trusted reverse proxy (for example `192.168.x.x`).
  The app then trusts its `X-Forwarded-Proto` header, so the session cookie gets the
  Secure flag over HTTPS. Name only the proxy, never `*`: the login throttle uses the
  client address it reports. Not needed for plain HTTP on a LAN.

See the README section "Authentication" for how these fit together.

## Health Check

The image contains a health check, so `docker ps` shows `healthy` once the web UI answers, also without
a compose file. A `healthcheck` in your own compose file replaces it; an older copy of `docker-compose.yml`
that has one keeps working.

It asks the health endpoint every 30 seconds, which stays reachable without a login:
```bash
curl http://localhost:8001/health
```

`healthy` means that the web UI answers, not that readings succeed. For that, see
[Reading Health](README.md#reading-health-and-home-assistant-alerts). Docker does not restart an unhealthy
container by itself.

## Restarts

The app relies on the restart policy of the container (`restart: unless-stopped`, or `--restart unless-stopped` with
`docker run`). After a restart, readings go on with the stored value.

**What ends the container, so that the policy starts it again:**

- **A crash, a reboot of the host or the memory limit**, see [Memory](#memory).
- **A hanging recognition.** If recognizing one digit or dial takes longer than 2 minutes, for example because the
  driver of the GPU hangs, the app reports the problem to Home Assistant and ends with exit code 1. The entities are
  unavailable until it is back. A running training and its queue are lost.

**What does not restart by itself:**

- **A recognition that hangs again after the restart.** The app ends only if it has recognized a whole reading since the
  start, otherwise it would restart forever. It stays up, the problem stays on, and the web UI can be opened. If the
  recognition answers after all, readings go on. Otherwise restart the container, then the host. With a GPU, setting
  `inference.device` to `CPU` and restarting the container shows whether its driver is the cause.
- **A hang while a model is loaded, or one that blocks the whole app.** The web UI does not answer, Docker shows
  `unhealthy`, and the problem sensor becomes unavailable after 5 minutes. Restart the container.
- **A hang while aligning the image or on a network drive that is gone.** The problem `reading_too_old` is reported after
  its limit. Restart the container once the drive is back.

Without a restart policy the container stays stopped after a hang, and all entities stay unavailable. Check it with
`docker inspect -f '{{.HostConfig.RestartPolicy.Name}} {{.RestartCount}}' watermeter-dashboard`: it shows the policy
and how often it was used.

## Memory

Readings need about 0.4 GB with the shipped models, and more with larger ones. Training needs much more and
runs in the same container. Without a limit, a large model can use up the memory of the host, so set a limit if
other services run there:

```yaml
# docker-compose.yml
    mem_limit: 4g
    memswap_limit: 4g   # the same value, otherwise the container also uses swap
```

With `docker run`, use `--memory 4g --memory-swap 4g`.

| Limit | Trainings that completed with it |
|-------|----------------------------------|
| `4g` | *Lightweight* models at every resolution; *Medium* models, ResNeXt-50 and ConvNeXt-V2 Tiny at 128px |
| `8g` | also *Medium* models, ResNeXt-50 and ConvNeXt-V2 Tiny at 224px, and EfficientNetV2-RW Medium at 128px |
| above `10g` | EfficientNetV2-RW Medium at 224px (it ran out of memory with 10 GB) |

Highest use in GB, measured with OpenVINO 2026.5 on the CPU, batch size 16, and readings every 10 seconds:

| Model | 128px | 224px |
|-------|-------|-------|
| ResNet-18 (default) | 1.3 | 1.9 |
| EfficientNet-Lite0 | 1.6 | 3.2 |
| MobileNetV3 Small | not measured | 1.2 |
| ConvNeXt Nano | 1.8 | 3.5 |
| EfficientNetV2-RW Tiny | 2.3 | 5.1 |
| EfficientNetV2-RW Small | 3.0 | 6.5 |
| ResNeXt-50 | 2.6 | 5.2 |
| ConvNeXt-V2 Tiny | 3.4 | 7.0 |
| EfficientNetV2-RW Medium | 5.3 | more than 10 |

Other models from the search were not measured. The use can differ between runs and machines, so leave some room.

**When the limit is reached,** the kernel ends the largest process, normally the app itself. The container then stops
with exit code 137, the restart policy starts it again, and readings continue with the last value after a few
seconds. The training and its queue are lost: the Training page shows no job and no error. Check
for it with `docker inspect -f '{{.RestartCount}}' watermeter-dashboard`, then use a smaller model, a lower
resolution or a higher limit. If only a helper process of the training is ended, readings go on and the training
is shown as failed.

## Logs and Core Dumps

- **Logs:** the compose file keeps at most 3 log files of 10 MB. With `docker run`, add
  `--log-opt max-size=10m --log-opt max-file=3`.
- **Core dumps** are switched off for the app, because they take several GB and can contain passwords. This also
  covers hosts that pass dumps to a crash handler such as `systemd-coredump` or `apport`. Commands that you
  start with `docker exec` are only covered by the setting in the compose file (`ulimits`), or by
  `--ulimit core=1` with `docker run`.

## Ports

- `8001` - Web dashboard and API

## Updating Configuration

**Via web UI (recommended):** Open `/config-editor` in the browser. Changes are applied
immediately — no restart needed.

**Via direct file edit:** Edit `./config/config.yaml` on the host, then restart:

```bash
docker compose restart
```

## Troubleshooting

**The log says "This CPU is not supported: it does not have AVX2":**
- The container checks the CPU first and stops before it changes any file. With a restart policy it
  tries again and again, so stop it with `docker compose down`.
- In a virtual machine, set the CPU type to `host`, then shut the VM down and start it again.
- A CPU that really lacks AVX2 is not supported, see [Requirements](#requirements).

**Container fails to start:**
- Check GPU access: `ls -l /dev/dri/renderD128`
- Verify config syntax: `docker compose config`

**The log says "ERROR: config.yaml is not valid YAML", "is empty" or "cannot be read":**
- The app cannot start, and with a restart policy it tries again and again. The message has the line and column where
  the error was noticed; the cause can be a line above, such as a missing quote or a wrong indentation.
- Correct `./config/config.yaml` on the host, then run `docker compose restart`. The config editor never writes such a
  file. To start over with the default configuration, move the file away: the next start creates a new one, and camera,
  regions and MQTT have to be set again.

**The log says that a setting "cannot be used":**
- The value has the wrong type, for example text instead of a number. The message says what is expected and what happens
  until then. Correct it at `/config-editor`, which shows the same list.

**Config not persisting:**
- Ensure `./config` directory has correct permissions
- Check volume mounts: `docker inspect watermeter`

**Models not found:**
- Use the `/training` page to train or import a model
- Check mounted model directory: `docker exec watermeter ls /app/models/digits/`

**The log says "Cannot write the path of the default model":**
- `config.yaml` is mounted read-only or the disk is full, so the default models are not installed and there are no
  readings. Make the file writable, or enter the two lines from the message yourself, then restart the container.

**The log says "Cannot write to /config" or "/app/models/...":**
- The app does not run as root and may not write to the mounted directory. Set `PUID` and `PGID` to its owner. On an
  SMB or NFS share, also check the `uid`, `gid` and write options of the mount.
- Without a writable `/config` the first start stops, because there is no `config.yaml` yet. Without writable models the
  web UI starts, but there are no readings.

**Forgot the admin password:**
- Run `docker exec -it -u watermeter watermeter python3 -m watermeter set-password`
  (logs out every session, no restart needed), or delete `./data/auth.json` so the setup
  page returns. Details: [Forgot the admin password](README.md#forgot-the-admin-password).

**Recovery command run without `-u watermeter`:**
- It still works: the file is handed back to the app user afterwards. Use `-u watermeter`
  anyway so the file never belongs to root, even briefly.

**HTTP 503 from every page (except `/health`):**
- `/data/auth.json` is damaged or unreadable. Fix its permissions, restore it from a
  backup, or delete it so the setup page returns. The container log names the problem.
- Or a password seed (`WATERMETER_ADMIN_PASSWORD` or `WATERMETER_ADMIN_PASSWORD_FILE`)
  could not be used. Fix it and restart, or run the recovery command above.

**The setup page appears after every restart:**
- `/data` is not on a persistent volume, so `auth.json` is lost when the container is
  recreated. Mount `./data:/data` (or seed the password with `WATERMETER_ADMIN_PASSWORD`).
