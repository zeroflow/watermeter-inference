FROM openvino/ubuntu24_runtime:2026.5.1
USER root

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gosu \
    libxcb1 \
    libxcb-shm0 \
    libxcb-randr0 \
    libxcb-render0 \
    libxcb-shape0 \
    libxcb-xfixes0 \
    && rm -rf /var/lib/apt/lists/*

# Python and pip are those of the virtual environment /opt/venv, which the base image puts first in PATH.
# Install PyTorch CPU-only FIRST (before timm/other deps that depend on torch).
# Below 2.16: that version removed torch.jit.trace, which the model export after a training needs.
RUN pip install --no-cache-dir "torch>=2.1.0,<2.16.0" torchvision --index-url https://download.pytorch.org/whl/cpu

# Install remaining Python dependencies (timm will reuse the CPU-only torch)
COPY requirements-docker.txt /tmp/requirements-docker.txt
RUN pip install --no-cache-dir -r /tmp/requirements-docker.txt && rm /tmp/requirements-docker.txt

# What the Training page says about the architectures of timm. Takes 2 to 4 minutes, so it comes before the app:
# the layer is built again only if the packages above or this script change.
COPY watermeter/architecture_facts.py /tmp/architecture_facts.py
RUN python3 /tmp/architecture_facts.py /opt/watermeter/architectures.json && rm /tmp/architecture_facts.py

# Create non-root user (UID 1000 to match typical host user for volume mounts).
# Remove all regular users and groups of the base image first, whatever their names are: one of them holds
# id 1000, and any other would block a PUID/PGID with its id. The build fails if 1000:1000 is not free.
RUN set -e; \
    for name in $(awk -F: '$3 >= 1000 && $3 < 60000 {print $1}' /etc/passwd); do userdel "$name"; done; \
    for name in $(awk -F: '$3 >= 1000 && $3 < 60000 {print $1}' /etc/group); do groupdel "$name"; done; \
    groupadd -g 1000 watermeter; \
    useradd -u 1000 -g watermeter -d /app -s /sbin/nologin watermeter; \
    test "$(id -u watermeter):$(id -g watermeter)" = "1000:1000"

# Set up directory structure (owned by watermeter user)
WORKDIR /app
RUN mkdir -p /config /config_default /data \
    /training/arrows/input \
    /training/arrows/ground_truth \
    /training/digits/input \
    /training/digits/ground_truth \
    /app/models \
    /app/.cache/huggingface \
    && chown -R watermeter:watermeter /app /config /data /training

ENV HF_HOME=/app/.cache/huggingface

# Copy application package
COPY watermeter/ /app/watermeter/
# Fails if a suggested architecture is not among them
RUN python3 -m watermeter.architectures

# Copy pretrained bootstrap models (auto-installed by entrypoint on first run)
COPY pretrained/digits/ /app/digits/selected/
COPY pretrained/arrows/ /app/arrows/selected/

# Copy default configuration
COPY config.yaml /config_default/config.yaml

# Copy and configure entrypoint
COPY docker-entrypoint.sh docker-init.sh docker-check-cpu.sh docker-set-model.py /
# curl (health check) and prlimit (entrypoint) come from the base image: fail the build if a new one lacks them.
RUN chmod +x /docker-entrypoint.sh /docker-init.sh /docker-check-cpu.sh && command -v curl && command -v prlimit

# Fix ownership of copied files
RUN chown -R watermeter:watermeter /app /config_default

# Expose port
EXPOSE 8001

# The only definition of the health check, docker-compose.yml has none. It tells whether the web UI answers, not
# whether readings succeed. curl, because starting Python every 30 seconds costs several times the CPU time.
# Failures in the start period do not count: the first start copies models and can be slow.
HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=120s \
    CMD ["curl", "-fsS", "--noproxy", "*", "-o", "/dev/null", "http://127.0.0.1:8001/health"]

# Entrypoint runs as root to fix volume permissions, then drops to watermeter via gosu.
# Set entrypoint and default command
ENTRYPOINT ["/docker-entrypoint.sh"]
CMD ["python3", "-m", "uvicorn", "watermeter.app:app", "--host", "0.0.0.0", "--port", "8001"]
