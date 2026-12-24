#!/bin/bash
# First-start setup: default config and models. The entrypoint runs it as watermeter, never as root: that user can
# change /app, /config and the models, so root could be led to run its code or to write through its links.
set -e

# Initialize config directory if empty
if [ ! -f /config/config.yaml ]; then
    echo "No config found, copying defaults..."
    cp /config_default/config.yaml /config/config.yaml
fi
echo "OK config"

# Symlink config to /app for application to use
ln -sfn /config/config.yaml /app/config.yaml

# Copy default digits model if models directory is empty
if [ -z "$(ls -A /app/models/digits 2>/dev/null)" ]; then
    MODEL_NAME=$(basename /app/digits/selected/*.xml .xml)
    # Update config first, and install the model only if that worked: otherwise the next start tries again
    if ! ls /app/digits/selected/*.xml >/dev/null 2>&1; then
        echo "INFO: No default digits model shipped. Train or import a model via the Training page."
    elif python3 /docker-set-model.py digits_model "/app/models/digits/${MODEL_NAME}/${MODEL_NAME}.xml" /config/config.yaml; then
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
    elif python3 /docker-set-model.py arrows_model "/app/models/arrows/${MODEL_NAME}/${MODEL_NAME}.xml" /config/config.yaml; then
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
