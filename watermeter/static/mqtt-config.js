const MqttConfig = (function () {

    // As in scheduling.py
    const DEFAULT_TRIGGER_MODE = 'mqtt';
    const DEFAULT_CYCLIC_INTERVAL = 300;
    const NO_BROKER = '192.168.x.x';  // placeholder of the shipped config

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

    /** Result of saving or testing; a fault is inverted, a doubt is marked. */
    function _showResult(id, text, state) {
        const el = document.getElementById(id);
        el.textContent = text;
        el.className = text ? ('wm-status ' + (state || '')).trim() : '';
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
        if (mqttFields) mqttFields.hidden = !showMqtt;
        if (cyclicFields) cyclicFields.hidden = !showCyclic;
    }

    // ============================================================
    // HA Toggle
    // ============================================================

    function _updateHaFields() {
        document.getElementById('ha-fields').hidden = !document.getElementById('ha-enabled').checked;
    }

    // ============================================================
    // Password Toggle
    // ============================================================

    function _setupPasswordToggle() {
        const btn = document.getElementById('mqtt-password-toggle');
        if (!btn) return;
        btn.addEventListener('click', function () {
            const input = document.getElementById('mqtt-password');
            if (!input) return;
            if (input.type === 'password') {
                input.type = 'text';
                btn.textContent = 'Hide password';
            } else {
                input.type = 'password';
                btn.textContent = 'Show password';
            }
        });
    }

    // ============================================================
    // Stored password (write-only: the server only says whether one is set)
    // ============================================================

    let _passwordStored = false;   // a password is stored that the server does not show
    let _loadedReference = '';     // a ${VAR} reference is not secret and is shown as it is
    let _clearPassword = false;    // the Clear button was pressed, applied on save

    function _renderPassword() {
        const state = document.getElementById('mqtt-password-state');
        const btn = document.getElementById('mqtt-password-clear');
        if (!state || !btn) return;
        if (_clearPassword) {
            state.textContent = 'The password will be removed when you save.';
        } else if (_passwordStored) {
            state.textContent = _getVal('mqtt-password') === ''
                ? 'A password is set. Leave the field empty to keep it.'
                : 'This replaces the stored password when you save.';
        } else {
            state.textContent = '';
        }
        btn.hidden = !_passwordStored;
        btn.textContent = _clearPassword ? 'Keep password' : 'Clear password';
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

    function _setupPasswordClear() {
        const input = document.getElementById('mqtt-password');
        const btn = document.getElementById('mqtt-password-clear');
        if (!input || !btn) return;
        btn.addEventListener('click', function () {
            _clearPassword = !_clearPassword;
            input.value = '';
            input.removeAttribute('aria-invalid');
            _renderPassword();
            _renderBrokerLock();
        });
        input.addEventListener('input', function () {
            input.removeAttribute('aria-invalid');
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
        input.setAttribute('aria-invalid', 'true');
        input.focus();
    }

    // ============================================================
    // Connection of the service, also shown while the step is folded
    // ============================================================

    const ASK_AGAIN_MS = 2000;     // a new connection takes a moment
    const ASK_AT_MOST = 10;
    let _connectionTimer = null;

    function _renderConnection(connection, hasBroker, asked) {
        clearTimeout(_connectionTimer);
        const el = document.getElementById('mqtt-connection');
        const problem = hasBroker && !connection.connected && connection.problem;
        el.textContent = problem ? 'MQTT is not connected. ' + problem : '';
        el.hidden = !problem;
        if (hasBroker && !connection.connected && !problem && asked < ASK_AT_MOST) {
            _connectionTimer = setTimeout(function () { _askForConnection(asked + 1); }, ASK_AGAIN_MS);
        }
    }

    async function _askForConnection(asked) {
        let connection = {};
        try {
            const resp = await fetch('/api/mqtt/config');
            if (resp.ok) connection = (await resp.json()).connection || {};
        } catch (e) {
            // asked again below; the page itself reports a lost server
        }
        _renderConnection(connection, true, asked);
    }

    // ============================================================
    // loadConfig
    // ============================================================

    async function loadConfig() {
        try {
            const resp = await fetch('/api/mqtt/config');
            const data = await resp.json();
            if (!resp.ok) {
                _loadFailed(data.message);
                return;
            }

            // MQTT broker settings
            const mqtt = data.mqtt || {};
            const hasBroker = !!mqtt.broker && mqtt.broker !== NO_BROKER;
            _setVal('mqtt-broker', hasBroker ? mqtt.broker : '');
            _setVal('mqtt-port', mqtt.port !== undefined ? mqtt.port : 1883);
            _setVal('mqtt-username', mqtt.username);
            // New references are accepted on the first setup only, so do not suggest them afterwards
            document.getElementById('mqtt-reference-hint').hidden = hasBroker;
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
            _loadedMqtt = mqtt;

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
            _updateHaFields();

            _setVal('ha-publish-topic', ha.publish_topic);
            _setVal('ha-discovery-prefix', ha.discovery_prefix !== undefined ? ha.discovery_prefix : 'homeassistant');
            // device_name may be in ha.device_name OR ha.device.name
            const deviceName = ha.device_name || (ha.device && ha.device.name) || '';
            _setVal('ha-device-name', deviceName);

            // Leaving MQTT out is offered until the step is finished in one way or the other
            document.getElementById('mqtt-skip').hidden =
                hasBroker || (triggerMode === 'cyclic' && (!window.setupMode || _savedHere));
            const without = document.getElementById('setup-without-mqtt');
            if (without) without.hidden = hasBroker;

            _loadedForm = _formValues();
            document.getElementById('mqtt-save-btn').disabled = false;
            _reportState(hasBroker, triggerMode, haEnabled, data.login_notes || []);
            _renderConnection(data.connection || {}, hasBroker, 0);

        } catch (e) {
            console.error('MqttConfig: failed to load config:', e);
            _loadFailed(e.message);
        }
    }

    /** Without the stored settings a save would replace them by an empty form. */
    function _loadFailed(message) {
        const text = 'The settings cannot be loaded. ' + (message || '');
        document.getElementById('mqtt-save-btn').disabled = true;
        _showResult('mqtt-save-result', text, 'fault');
        setMqttState({ done: true, text: text });
    }

    /** Tell the page whether this step is finished, and its result in words. */
    function _reportState(hasBroker, triggerMode, haEnabled, notes) {
        const cyclic = triggerMode === 'cyclic';
        const without = !hasBroker && cyclic && !haEnabled;
        const parts = [
            hasBroker ? 'Broker ' + _getVal('mqtt-broker') + ':' + _getVal('mqtt-port') : 'No broker',
            { mqtt: 'reading on an MQTT message', cyclic: 'reading at a fixed interval',
                both: 'reading at a fixed interval and on an MQTT message' }[triggerMode],
            haEnabled ? 'Home Assistant on' : 'Home Assistant off'
        ];
        setMqttState({
            // The meter also runs without a broker, but the first setup asks once
            done: hasBroker || (cyclic && (!window.setupMode || _savedHere)),
            text: [without
                ? 'Left out. The app reads at a fixed interval and sends nothing to Home Assistant. Select Change to set up MQTT.'
                : parts.filter(Boolean).join(', ') + '.'].concat(notes).join(' ')
        });
    }

    // ============================================================
    // Unsaved changes
    // ============================================================

    let _loadedMqtt = {};          // the stored section, for what the form does not show
    let _loadedForm = '';
    let _savedHere = false;

    function _formValues() {
        return JSON.stringify([...document.querySelectorAll('#mqtt-edit input')].map(function (el) {
            return el.type === 'checkbox' || el.type === 'radio' ? el.checked : el.value;
        }));
    }

    function hasDraft() {
        return _loadedForm !== '' && (_clearPassword || _formValues() !== _loadedForm);
    }

    function discard() {
        _showResult('mqtt-save-result', '');
        _showResult('mqtt-test-result', '');
        ['mqtt-broker', 'mqtt-port', 'mqtt-password'].forEach(function (id) {
            document.getElementById(id).removeAttribute('aria-invalid');
        });
        return loadConfig();
    }

    // ============================================================
    // save
    // ============================================================

    async function save() {
        // Clear previous errors
        ['mqtt-broker', 'mqtt-port', 'mqtt-password'].forEach(function (id) {
            const el = document.getElementById(id);
            if (el) el.removeAttribute('aria-invalid');
        });
        _showResult('mqtt-save-result', '');

        const triggerMode = _getCheckedRadio('trigger-mode') || DEFAULT_TRIGGER_MODE;
        const broker = _getVal('mqtt-broker').trim();
        const portStr = _getVal('mqtt-port').trim();
        const port = parseInt(portStr, 10);

        // Validation
        const needsBroker = (triggerMode === 'mqtt' || triggerMode === 'both');
        const wrong = [];
        if (needsBroker && !broker) {
            wrong.push(['mqtt-broker', 'Enter the address of the broker, or choose the fixed interval.']);
        }
        if (portStr && (isNaN(port) || port < 1 || port > 65535)) {
            wrong.push(['mqtt-port', 'Enter a port between 1 and 65535.']);
        }
        if (wrong.length) {
            wrong.forEach(function (entry) {
                document.getElementById(entry[0]).setAttribute('aria-invalid', 'true');
            });
            _showResult('mqtt-save-result', wrong.map(function (entry) { return entry[1]; }).join(' '), 'fault');
            document.getElementById(wrong[0][0]).focus();
            return;
        }

        const haEnabled = !!(document.getElementById('ha-enabled') && document.getElementById('ha-enabled').checked);

        const payload = {
            mqtt: {
                broker: broker,
                port: port || 1883,
                username: _getVal('mqtt-username').trim(),
                client_id: _getVal('mqtt-client-id').trim(),
                keepalive: _loadedMqtt.keepalive !== undefined ? _loadedMqtt.keepalive : 60,
                trigger_topic: _getVal('trigger-topic').trim(),
                trigger_payload: _getVal('trigger-payload').trim(),
                reset_topic: _loadedMqtt.reset_topic !== undefined ? _loadedMqtt.reset_topic : 'watermeter/reset'
            },
            trigger: {
                mode: triggerMode,
                cyclic_interval: parseInt(_getVal('cyclic-interval'), 10) || DEFAULT_CYCLIC_INTERVAL
            },
            homeassistant: {
                enabled: haEnabled,
                publish_topic: _getVal('ha-publish-topic').trim(),
                discovery_prefix: _getVal('ha-discovery-prefix').trim() || 'homeassistant',
                device_name: _getVal('ha-device-name').trim()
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
            saveBtn.textContent = 'Saving';
        }

        try {
            const resp = await fetch('/api/mqtt/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await resp.json();

            if (data.success) {
                _savedHere = true;
                await loadConfig();  // replaces a typed password by "a password is set"
                stepSaved('mqtt');
            } else {
                _showResult('mqtt-save-result', data.message || 'The settings were not saved.', 'fault');
                _askForPassword(data);
            }
        } catch (e) {
            _showResult('mqtt-save-result', 'The settings were not saved: ' + e.message, 'fault');
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = 'Save MQTT settings';
            }
        }
    }

    // ============================================================
    // skip
    // ============================================================

    /** Without a broker: read at the stored interval and send nothing. All other settings stay as they are. */
    async function skip() {
        const typed = _getVal('mqtt-broker').trim();
        if (typed && !confirm('Leave out MQTT and discard what you have entered here?')) return;
        const btn = document.getElementById('mqtt-skip-btn');
        btn.disabled = true;
        _showResult('mqtt-skip-result', '');
        try {
            const resp = await fetch('/api/mqtt/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ trigger: { mode: 'cyclic' }, homeassistant: { enabled: false } })
            });
            const data = await resp.json();
            if (!data.success) throw new Error(data.message || 'The server refused it.');
            _savedHere = true;
            _showResult('mqtt-save-result', '');
            await loadConfig();
            stepSaved('mqtt');
        } catch (e) {
            _showResult('mqtt-skip-result', 'MQTT was not left out: ' + e.message, 'fault');
        } finally {
            btn.disabled = false;
        }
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

        const btn = document.getElementById('mqtt-test-btn');

        if (!broker) {
            _showResult('mqtt-test-result', 'Enter the address of the broker.', 'fault');
            return;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Testing';
        }
        _showResult('mqtt-test-result', 'Connecting to the broker');

        try {
            const resp = await fetch('/api/mqtt/test', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
            const data = await resp.json();

            if (data.success) {
                const warned = data.warnings && data.warnings.length > 0;
                let msg = data.message || 'Connection successful.';
                if (warned) {
                    msg += ' Warnings: ' + data.warnings.join('; ');
                }
                _showResult('mqtt-test-result', msg, warned ? 'check' : '');
            } else {
                _showResult('mqtt-test-result', data.message || 'Connection failed.', 'fault');
                _askForPassword(data);
            }
        } catch (e) {
            _showResult('mqtt-test-result', 'Connection failed: ' + e.message, 'fault');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = 'Test connection';
            }
        }
    }

    // ============================================================
    // init
    // ============================================================

    function init() {
        _setupTriggerModeRadios();
        document.getElementById('ha-enabled').addEventListener('change', _updateHaFields);
        document.getElementById('mqtt-save-btn').addEventListener('click', save);
        document.getElementById('mqtt-test-btn').addEventListener('click', testConnection);
        document.getElementById('mqtt-skip-btn').addEventListener('click', skip);
        _setupPasswordToggle();
        _setupPasswordClear();
        const username = document.getElementById('mqtt-username');
        if (username) username.addEventListener('input', _renderBrokerLock);
        loadConfig();
    }

    // ============================================================
    // Public API
    // ============================================================

    return { init, loadConfig, save, skip, testConnection, hasDraft, discard };

})();

document.addEventListener('DOMContentLoaded', function () {
    if (document.getElementById('step-mqtt')) {
        MqttConfig.init();
    }
});
