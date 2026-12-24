const MqttConfig = (function () {

    // As in scheduling.py
    const DEFAULT_TRIGGER_MODE = 'mqtt';
    const DEFAULT_CYCLIC_INTERVAL = 300;

    // ============================================================
    // Private helpers
    // ============================================================

    function _getVal(id) {
        const el = document.getElementById(id);
        return el ? el.value : '';
    }

    function _setVal(id, value) {
        const el = document.getElementById(id);
        if (el) el.value = (value !== null && value !== undefined) ? value : '';
    }

    function _setChecked(id, checked) {
        const el = document.getElementById(id);
        if (el) el.checked = !!checked;
    }

    function _show(id) {
        const el = document.getElementById(id);
        if (el) el.style.display = 'block';
    }

    function _hide(id) {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
    }

    function _getCheckedRadio(name) {
        const radios = document.querySelectorAll(`input[name="${name}"]`);
        for (const r of radios) {
            if (r.checked) return r.value;
        }
        return null;
    }

    function _setCheckedRadio(name, value) {
        const radios = document.querySelectorAll(`input[name="${name}"]`);
        for (const r of radios) {
            r.checked = (r.value === value);
        }
    }

    // ============================================================
    // Trigger Mode Radios
    // ============================================================

    function _setupTriggerModeRadios() {
        const radios = document.querySelectorAll('input[name="trigger-mode"]');
        radios.forEach(function (radio) {
            radio.addEventListener('change', function () {
                _updateTriggerFields(this.value);
            });
        });
        // Set initial state from whatever is currently checked
        const current = _getCheckedRadio('trigger-mode');
        if (current) _updateTriggerFields(current);
    }

    function _updateTriggerFields(mode) {
        const showMqtt = (mode === 'mqtt' || mode === 'both');
        const showCyclic = (mode === 'cyclic' || mode === 'both');
        const mqttFields = document.getElementById('trigger-mqtt-fields');
        const cyclicFields = document.getElementById('trigger-cyclic-fields');
        if (mqttFields) mqttFields.style.display = showMqtt ? 'block' : 'none';
        if (cyclicFields) cyclicFields.style.display = showCyclic ? 'block' : 'none';
    }

    // ============================================================
    // HA Toggle
    // ============================================================

    function _setupHaToggle() {
        const toggle = document.getElementById('ha-enabled');
        if (!toggle) return;
        toggle.addEventListener('change', function () {
            const haFields = document.getElementById('ha-fields');
            if (haFields) haFields.style.display = this.checked ? 'block' : 'none';
        });
        // Set initial state
        const haFields = document.getElementById('ha-fields');
        if (haFields) haFields.style.display = toggle.checked ? 'block' : 'none';
    }

    // ============================================================
    // Password Toggle
    // ============================================================

    function _setupPasswordToggle() {
        const btn = document.getElementById('mqtt-password-toggle');
        if (!btn) return;
        btn.addEventListener('click', function () {
            const input = document.getElementById('mqtt-password');
            const eye = document.getElementById('mqtt-password-eye');
            if (!input) return;
            if (input.type === 'password') {
                input.type = 'text';
                if (eye) eye.textContent = '\uD83D\uDE48'; // see-no-evil as "hide" indicator
            } else {
                input.type = 'password';
                if (eye) eye.textContent = '\uD83D\uDC41\uFE0F';
            }
        });
    }

    // ============================================================
    // Stored password (write-only: the server only says whether one is set)
    // ============================================================

    let _passwordStored = false;   // a password is stored that the server does not show
    let _loadedReference = '';     // a ${VAR} reference is not secret and is shown as it is
    let _clearPassword = false;    // the Clear button was pressed, applied on save
    let _emptyPlaceholder = '';

    function _renderPassword() {
        const input = document.getElementById('mqtt-password');
        const btn = document.getElementById('mqtt-password-clear');
        if (!input || !btn) return;
        if (_clearPassword) {
            input.placeholder = 'Password will be removed when you save';
        } else if (_passwordStored) {
            input.placeholder = 'Password set. Leave empty to keep it';
        } else {
            input.placeholder = _emptyPlaceholder;
        }
        btn.hidden = !_passwordStored;
        btn.textContent = _clearPassword ? 'Undo' : 'Clear';
        btn.title = _clearPassword ? 'Keep the stored password' : 'Remove the stored password';
    }

    // ============================================================
    // Broker lock: a password from the environment only goes to the saved broker
    // ============================================================

    let _brokerLock = [];          // from the server: MQTT_PASSWORD, or the fields that contain a reference
    let _savedBroker = {};         // values of the broker and port fields as loaded

    // Replacing every reference by a value ends the lock, unless the variable MQTT_PASSWORD is set
    function _brokerLocked() {
        const kept = { username: false, password: !_passwordRemoved() && _getVal('mqtt-password') === '' };
        return _brokerLock.some(function (source) {
            return source === 'MQTT_PASSWORD' || kept[source] || /\$\{\w+\}/.test(_getVal('mqtt-' + source));
        });
    }

    function _renderBrokerLock() {
        const locked = _brokerLocked();
        ['mqtt-broker', 'mqtt-port'].forEach(function (id) {
            const el = document.getElementById(id);
            if (!el) return;
            if (locked) el.value = _savedBroker[id];
            el.readOnly = locked;
        });
        const reason = document.getElementById('mqtt-broker-lock');
        if (!reason) return;
        reason.hidden = !locked;
        const variable = _brokerLock[0] === 'MQTT_PASSWORD';
        reason.textContent = 'Locked, because the login uses ' +
            (variable ? 'the variable MQTT_PASSWORD. ' : 'an environment variable. ') +
            'Change the broker in config.yaml on the host and restart the container' +
            (variable ? '.' : ', or replace the ${...} reference by a value here.');
    }

    // References in the login that the service cannot use, for example because the variable is not set
    function _renderLoginNotes(notes) {
        const el = document.getElementById('mqtt-login-notes');
        if (!el) return;
        el.textContent = notes.join(' ');
        el.hidden = notes.length === 0;
    }

    // New references are accepted on the first setup only, so do not suggest them afterwards
    function _hideReferenceHints(broker) {
        if (!broker || broker === '192.168.x.x') return;
        _emptyPlaceholder = '';
        const username = document.getElementById('mqtt-username');
        if (username) username.placeholder = '';
    }

    function _setupPasswordClear() {
        const input = document.getElementById('mqtt-password');
        const btn = document.getElementById('mqtt-password-clear');
        if (!input || !btn) return;
        _emptyPlaceholder = input.placeholder;
        btn.addEventListener('click', function () {
            _clearPassword = !_clearPassword;
            input.value = '';
            input.classList.remove('error');
            _renderPassword();
            _renderBrokerLock();
        });
        input.addEventListener('input', function () {
            input.classList.remove('error');
            _clearPassword = false;  // typing replaces the password instead
            _renderPassword();
            _renderBrokerLock();
        });
    }

    // True when the owner removed the password: with the button, or by emptying a visible reference
    function _passwordRemoved() {
        return _clearPassword || (_loadedReference !== '' && _getVal('mqtt-password') === '');
    }

    function _askForPassword(data) {
        const input = document.getElementById('mqtt-password');
        if (!data.password_required || !input) return;
        input.classList.add('error');
        input.focus();
    }

    // ============================================================
    // loadConfig
    // ============================================================

    async function loadConfig() {
        try {
            const resp = await fetch('/api/mqtt/config');
            const data = await resp.json();
            if (!resp.ok) {
                const resultEl = document.getElementById('mqtt-save-result');
                if (resultEl) {
                    resultEl.textContent = data.message || 'The settings cannot be loaded.';
                    resultEl.className = 'error';
                }
                return;
            }

            // MQTT broker settings
            const mqtt = data.mqtt || {};
            _setVal('mqtt-broker', mqtt.broker);
            _setVal('mqtt-port', mqtt.port !== undefined ? mqtt.port : 1883);
            _setVal('mqtt-username', mqtt.username);
            _hideReferenceHints(mqtt.broker);
            _passwordStored = !!data.password_stored;
            _loadedReference = _passwordStored ? '' : String(mqtt.password || '');
            _clearPassword = false;
            _setVal('mqtt-password', _loadedReference);
            _renderPassword();
            _brokerLock = data.broker_lock || [];
            _savedBroker = { 'mqtt-broker': _getVal('mqtt-broker'), 'mqtt-port': _getVal('mqtt-port') };
            _renderBrokerLock();
            _renderLoginNotes(data.login_notes || []);
            _setVal('mqtt-client-id', mqtt.client_id);

            // Trigger mode
            const trigger = data.trigger || {};
            const triggerMode = trigger.mode || DEFAULT_TRIGGER_MODE;
            _setCheckedRadio('trigger-mode', triggerMode);
            _updateTriggerFields(triggerMode);

            // Trigger topic — may be in mqtt.trigger_topic OR trigger.mqtt_topic
            const triggerTopic = mqtt.trigger_topic || trigger.mqtt_topic || '';
            _setVal('trigger-topic', triggerTopic);
            _setVal('trigger-payload', mqtt.trigger_payload || trigger.trigger_payload || '');
            _setVal('cyclic-interval',
                trigger.cyclic_interval !== undefined ? trigger.cyclic_interval : DEFAULT_CYCLIC_INTERVAL);

            // Home Assistant settings
            const ha = data.homeassistant || {};
            const haEnabled = !!(ha.enabled);
            _setChecked('ha-enabled', haEnabled);
            const haFields = document.getElementById('ha-fields');
            if (haFields) haFields.style.display = haEnabled ? 'block' : 'none';

            _setVal('ha-publish-topic', ha.publish_topic);
            _setVal('ha-discovery-prefix', ha.discovery_prefix !== undefined ? ha.discovery_prefix : 'homeassistant');
            // device_name may be in ha.device_name OR ha.device.name
            const deviceName = ha.device_name || (ha.device && ha.device.name) || '';
            _setVal('ha-device-name', deviceName);
            _setVal('ha-sensor-type', ha.sensor_type || 'sensor');
            _setVal('ha-unit', ha.unit || 'm3');
            _setVal('ha-update-interval', ha.update_interval !== undefined ? ha.update_interval : 60);

        } catch (e) {
            console.error('MqttConfig: failed to load config:', e);
        }
    }

    // ============================================================
    // save
    // ============================================================

    async function save() {
        const resultEl = document.getElementById('mqtt-save-result');

        // Clear previous errors
        ['mqtt-broker', 'mqtt-port', 'mqtt-password'].forEach(function (id) {
            const el = document.getElementById(id);
            if (el) el.classList.remove('error');
        });
        if (resultEl) {
            resultEl.textContent = '';
            resultEl.className = '';
        }

        const triggerMode = _getCheckedRadio('trigger-mode') || DEFAULT_TRIGGER_MODE;
        const broker = _getVal('mqtt-broker').trim();
        const portStr = _getVal('mqtt-port').trim();
        const port = parseInt(portStr, 10);

        // Validation
        const needsBroker = (triggerMode === 'mqtt' || triggerMode === 'both');
        let valid = true;

        if (needsBroker && !broker) {
            const el = document.getElementById('mqtt-broker');
            if (el) el.classList.add('error');
            if (resultEl) {
                resultEl.textContent = 'Broker address is required for MQTT trigger mode.';
                resultEl.className = 'error';
            }
            valid = false;
        }

        if (portStr && (isNaN(port) || port < 1 || port > 65535)) {
            const el = document.getElementById('mqtt-port');
            if (el) el.classList.add('error');
            if (resultEl) {
                const msg = 'Port must be between 1 and 65535.';
                resultEl.textContent = valid ? msg : resultEl.textContent + ' ' + msg;
                resultEl.className = 'error';
            }
            valid = false;
        }

        if (!valid) return;

        const haEnabled = !!(document.getElementById('ha-enabled') && document.getElementById('ha-enabled').checked);

        const payload = {
            mqtt: {
                broker: broker,
                port: port || 1883,
                username: _getVal('mqtt-username').trim(),
                client_id: _getVal('mqtt-client-id').trim(),
                keepalive: 60,
                trigger_topic: _getVal('trigger-topic').trim(),
                trigger_payload: _getVal('trigger-payload').trim(),
                reset_topic: 'watermeter/reset'
            },
            trigger: {
                mode: triggerMode,
                cyclic_interval: parseInt(_getVal('cyclic-interval'), 10) || DEFAULT_CYCLIC_INTERVAL
            },
            homeassistant: {
                enabled: haEnabled,
                publish_topic: _getVal('ha-publish-topic').trim(),
                discovery_prefix: _getVal('ha-discovery-prefix').trim() || 'homeassistant',
                device_name: _getVal('ha-device-name').trim(),
                sensor_type: _getVal('ha-sensor-type') || 'sensor',
                unit: _getVal('ha-unit') || 'm3',
                update_interval: parseInt(_getVal('ha-update-interval'), 10) || 60
            }
        };

        // An untouched password is left out, which keeps the stored one
        if (_passwordRemoved()) {
            payload.mqtt.clear_password = true;
        } else if (_getVal('mqtt-password')) {
            payload.mqtt.password = _getVal('mqtt-password');
        }

        const saveBtn = document.getElementById('mqtt-save-btn');
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.textContent = 'Saving...';
        }

        try {
            const resp = await fetch('/api/mqtt/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await resp.json();

            if (data.success) {
                _hide('mqtt-edit');
                _show('mqtt-saved');
                await loadConfig();  // replaces a typed password by "password set"

                if (resultEl) {
                    resultEl.textContent = data.message || 'Settings saved.';
                    resultEl.className = 'success';
                }

                // In setup mode, show setup-complete
                if (window.setupMode) {
                    const el = document.getElementById('setup-complete');
                    if (el) el.style.display = 'block';
                }
            } else {
                if (resultEl) {
                    resultEl.textContent = data.message || 'Save failed.';
                    resultEl.className = 'error';
                }
                _askForPassword(data);
            }
        } catch (e) {
            if (resultEl) {
                resultEl.textContent = 'Save failed: ' + e.message;
                resultEl.className = 'error';
            }
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = 'Save & Continue';
            }
        }
    }

    // ============================================================
    // edit
    // ============================================================

    function edit() {
        _show('mqtt-edit');
        _hide('mqtt-saved');
    }

    // ============================================================
    // testConnection
    // ============================================================

    async function testConnection() {
        const broker = _getVal('mqtt-broker').trim();
        const portStr = _getVal('mqtt-port').trim();
        const username = _getVal('mqtt-username').trim();
        const body = {
            broker: broker,
            port: parseInt(portStr, 10) || 1883,
            username: username
        };
        // Left out: the server uses the stored password, but only for the saved broker
        if (_passwordRemoved()) {
            body.password = '';
        } else if (_getVal('mqtt-password')) {
            body.password = _getVal('mqtt-password');
        }

        const resultEl = document.getElementById('mqtt-test-result');
        const btn = document.getElementById('mqtt-test-btn');

        if (!broker) {
            if (resultEl) {
                resultEl.textContent = '\u274c Broker address is required.';
                resultEl.className = 'error';
            }
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Testing...';
        }
        if (resultEl) {
            resultEl.textContent = 'Testing connection...';
            resultEl.className = '';
        }

        try {
            const resp = await fetch('/api/mqtt/test', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
            const data = await resp.json();

            if (data.success) {
                const warned = data.warnings && data.warnings.length > 0;
                let msg = (warned ? '\u26a0\ufe0f ' : '\u2705 ') + (data.message || 'Connection successful.');
                if (warned) {
                    msg += ' Warnings: ' + data.warnings.join('; ');
                }
                if (resultEl) {
                    resultEl.textContent = msg;
                    resultEl.className = warned ? 'warning' : 'success';
                }
            } else {
                if (resultEl) {
                    resultEl.textContent = '\u274c ' + (data.message || 'Connection failed.');
                    resultEl.className = 'error';
                }
                _askForPassword(data);
            }
        } catch (e) {
            if (resultEl) {
                resultEl.textContent = '\u274c Connection error: ' + e.message;
                resultEl.className = 'error';
            }
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = 'Test Connection';
            }
        }
    }

    // ============================================================
    // init
    // ============================================================

    function init() {
        _setupTriggerModeRadios();
        _setupHaToggle();
        _setupPasswordToggle();
        _setupPasswordClear();
        const username = document.getElementById('mqtt-username');
        if (username) username.addEventListener('input', _renderBrokerLock);
        loadConfig();
    }

    // ============================================================
    // Public API
    // ============================================================

    return { init, loadConfig, save, edit, testConnection };

})();

document.addEventListener('DOMContentLoaded', function () {
    if (document.getElementById('step-mqtt')) {
        MqttConfig.init();
    }
});
