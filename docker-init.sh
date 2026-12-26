#!/bin/bash
# First-start setup: default config and models. The entrypoint runs it as watermeter, never as root: that user can
# change /app, /config and the models, so root could be led to run its code or to write through its links.
set -e

not_writable() {
    echo "ERROR: Cannot write to $1 as user $(id -u):$(id -g). $2" >&2
    echo "       Set PUID and PGID to the owner of the mounted directory. On an SMB or NFS share, also check the" >&2
    echo "       uid, gid and write options of the mount." >&2
}

# Usage: install_model <digits|arrows> <classes as JSON>
# Installs the shipped model if there is none yet. Without a model the app still starts and shows the web UI.
install_model() {
    local type=$1 classes=$2 name dir
    if [ -n "$(ls -A "/app/models/$type" 2>/dev/null)" ]; then
        echo "OK $type models (existing)"
        return
    fi
    if ! ls "/app/$type/selected/"*.xml >/dev/null 2>&1; then
        echo "INFO: No default $type model shipped. Train or import a model via the Training page."
        return
    fi
    name=$(basename "/app/$type/selected/"*.xml .xml)
    dir="/app/models/$type/$name"
    if ! mkdir -p "/app/models/$type" || [ ! -w "/app/models/$type" ]; then
        not_writable "/app/models/$type" "The app starts without the default $type model."
        return
    fi
    # Update config first, and install the model only if that worked: otherwise the next start tries again
    python3 /docker-set-model.py "${type}_model" "$dir/$name.xml" /config/config.yaml || return 0
    if ! { mkdir "$dir" && cp "/app/$type/selected/"* "$dir/"; }; then
        echo "ERROR: The default $type model could not be copied completely (disk full?). The app starts without it." >&2
        echo "       Free some space, delete the folder $dir and restart the container." >&2
        return
    fi

    # Create metadata if not already shipped with model
    if [ ! -f "$dir/metadata.json" ]; then
        cat > "$dir/metadata.json" <<EOF
{
  "model_type": "$type",
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "notes": "Default model (shipped with container)",
  "classes": $classes,
  "resolution": 128
}
EOF
    fi
    echo "OK $type model: $name"
}

# Initialize config directory if empty
if [ ! -f /config/config.yaml ]; then
    echo "No config found, copying defaults..."
    # Only for its owner: it will contain passwords
    if ! (umask 077 && cp /config_default/config.yaml /config/config.yaml); then
        not_writable /config "The app cannot start without a config.yaml."
        exit 1
    fi
fi
echo "OK config"

# Symlink config to /app for application to use
ln -sfn /config/config.yaml /app/config.yaml

install_model digits '["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "NAN"]'
install_model arrows '["0.0", "1.0", "2.0", "3.0", "4.0", "5.0", "6.0", "7.0", "8.0", "9.0"]'
