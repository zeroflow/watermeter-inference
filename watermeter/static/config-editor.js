const MONACO_URL = 'https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs';
const MONACO_TIMEOUT_MS = 10000;

let editor = null; // the Monaco editor or the plain text field: both offer getValue() and setValue()
let originalContent = '';
let loadedVersion = null; // of the file as loaded or saved here; the server refuses to replace another one
let hasUnsavedChanges = false;

loadMonaco();

// Load Monaco from its CDN. Without internet access the request fails or hangs; both lead to the plain text field.
function loadMonaco() {
    let decided = false;
    const decide = (init) => {
        if (decided) return; // whatever arrives later must not replace a field that is already in use
        decided = true;
        clearTimeout(timer);
        init();
        // Hide loading overlay
        document.getElementById('loading-overlay').hidden = true;
        // Load config and HA publish state
        loadConfig();
        loadHaPublishState();
    };
    const fallBack = () => decide(initPlainEditor);
    const timer = setTimeout(fallBack, MONACO_TIMEOUT_MS);

    const loader = document.createElement('script');
    loader.src = MONACO_URL + '/loader.js';
    loader.onerror = fallBack;
    loader.onload = () => {
        require.config({ paths: { 'vs': MONACO_URL } });
        require(['vs/editor/editor.main'], () => decide(initMonaco), fallBack);
    };
    document.head.appendChild(loader);
}

// Plain text field with the same functions, for browsers that cannot reach the CDN
function initPlainEditor() {
    const field = document.createElement('textarea');
    field.id = 'plain-editor';
    field.className = 'plain-editor';
    field.spellcheck = false;
    field.wrap = 'off';
    field.setAttribute('autocapitalize', 'off');
    field.setAttribute('aria-label', 'config.yaml');
    field.addEventListener('input', trackChanges);
    field.addEventListener('keydown', (e) => {
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's') {
            e.preventDefault();
            saveConfig();
        }
    });
    document.getElementById('editor').appendChild(field);
    document.getElementById('plain-editor-note').hidden = false;
    editor = {
        getValue: () => field.value,
        setValue: (text) => { field.value = text; },
    };
}

function trackChanges() {
    hasUnsavedChanges = editor.getValue() !== originalContent;
    updateStatus();
}

function initMonaco() {
    // Register YAML language configuration
    monaco.languages.register({ id: 'yaml' });

    // Create editor
    editor = monaco.editor.create(document.getElementById('editor'), {
        value: '# Loading config...',
        language: 'yaml',
        ariaLabel: 'config.yaml',
        fontFamily: '"B612 Mono", monospace',
        automaticLayout: true,
        minimap: { enabled: false },
        fontSize: 14,
        lineNumbers: 'on',
        renderWhitespace: 'selection',
        scrollBeyondLastLine: false,
        wordWrap: 'on',
        tabSize: 2,
        insertSpaces: true,
        formatOnPaste: false,  // Don't auto-format to preserve comments
        formatOnType: false,
    });

    // In the editor the Tab key writes, so say how to get out with the keyboard
    document.getElementById('editor-tab-hint').hidden = false;

    applyMonacoTheme();
    new MutationObserver(applyMonacoTheme).observe(document.documentElement, { attributeFilter: ['data-theme'] });
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyMonacoTheme);
    // Monaco measures the characters once, possibly before the font has arrived
    document.fonts.load('14px "B612 Mono"').then(() => monaco.editor.remeasureFonts());

    // Track changes
    editor.onDidChangeModelContent(trackChanges);

    // Keyboard shortcuts
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
        saveConfig();
    });
}

// Monaco cannot use CSS variables, so its theme is made from the current values of the tokens
function applyMonacoTheme() {
    const style = getComputedStyle(document.documentElement);
    const token = (name) => style.getPropertyValue('--' + name).trim();
    monaco.editor.defineTheme('zaehlwerk', {
        base: style.colorScheme === 'dark' ? 'vs-dark' : 'vs',
        inherit: false,
        rules: [
            { token: '', foreground: token('ink'), background: token('plate') },
            { token: 'comment', foreground: token('ink-2') },
            { token: 'type', foreground: token('cabinet') }, // the keys
        ],
        colors: {
            'editor.background': token('plate'),
            'editor.foreground': token('ink'),
            'editorCursor.foreground': token('ink'),
            'editorLineNumber.foreground': token('ink-2'),
            'editorLineNumber.activeForeground': token('ink'),
            'editor.selectionBackground': token('well'),
            'editor.inactiveSelectionBackground': token('panel'),
            'editor.lineHighlightBorder': token('line'),
            'editor.findMatchBackground': token('check-tint'),
            'editor.findMatchHighlightBackground': token('well'),
            'editorWidget.background': token('plate'),
            'editorWidget.foreground': token('ink'),
            'editorWidget.border': token('line-strong'),
            'editorHoverWidget.background': token('plate'),
            'input.background': token('plate'),
            'input.foreground': token('ink'),
            'input.border': token('line-strong'),
            'menu.background': token('plate'),
            'menu.foreground': token('ink'),
            'menu.selectionBackground': token('well'),
            'menu.selectionForeground': token('ink'),
            'quickInput.background': token('plate'),
            'quickInput.foreground': token('ink'),
            'quickInputList.focusBackground': token('well'),
            'quickInputList.focusForeground': token('ink'),
            'scrollbarSlider.background': token('line'),
            'scrollbarSlider.hoverBackground': token('line-strong'),
            'scrollbarSlider.activeBackground': token('line-strong'),
            'focusBorder': token('cabinet'),
        },
    });
    monaco.editor.setTheme('zaehlwerk');
}

function setStatus(text, unsaved = false) {
    const el = document.getElementById('editor-status');
    if (el.textContent !== text) el.textContent = text;
    el.className = unsaved ? 'unsaved' : '';
}

function updateStatus() {
    setStatus(hasUnsavedChanges ? 'Unsaved changes' : 'No unsaved changes', hasUnsavedChanges);
    document.getElementById('save-btn').disabled = !hasUnsavedChanges;
}

async function loadConfig() {
    if (!editor) return; // still loading; the config follows
    if (hasUnsavedChanges && !confirm('Discard your unsaved changes and load the current configuration?')) return;
    try {
        setStatus('Loading');

        const response = await fetch('/api/config');
        const data = await response.json();

        if (data.success) {
            editor.setValue(data.content);
            originalContent = editor.getValue(); // both editors may normalize line endings
            loadedVersion = data.version;
            hideMessage(); // a conflict is solved now
            showRefreshInterval(data.refresh);
            showUnusable(data.unusable);
            hasUnsavedChanges = false;
            updateStatus();
        } else {
            showMessage('The configuration cannot be loaded. ' + data.message, 'error');
            setStatus('Not loaded');
        }
    } catch (error) {
        console.error('Error loading config:', error);
        showMessage('The configuration cannot be loaded. ' + error.message, 'error');
        setStatus('Not loaded');
    }
}

async function saveConfig() {
    if (!hasUnsavedChanges) return;

    const saveBtn = document.getElementById('save-btn');

    try {
        saveBtn.disabled = true;
        setStatus('Saving');

        const content = editor.getValue();

        const response = await fetch('/api/config/save', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                content: content,
                save_option: 'saveonly',
                version: loadedVersion
            })
        });

        const data = await response.json();

        if (data.success) {
            originalContent = content;
            loadedVersion = data.version;
            trackChanges(); // typing goes on during the request
            showMessage(data.message, 'success');
            showRefreshInterval(data.refresh);
            showUnusable(data.unusable);
            loadHaPublishState();
        } else {
            // Until Reload or the next save, because there is something to do first
            showMessage('Not saved. ' + data.message, 'error', data.conflict || data.unusable);
            setStatus('Not saved', true);
        }
    } catch (error) {
        console.error('Error saving config:', error);
        showMessage('Not saved. ' + error.message, 'error');
        setStatus('Not saved', true);
    } finally {
        saveBtn.disabled = !hasUnsavedChanges;
    }
}

let hideMessageTimer = null;
function showMessage(text, type, keep = false) {
    const toast = document.getElementById('message-toast');
    toast.textContent = text;
    toast.className = 'wm-status wm-toast' + (type === 'error' ? ' fault' : '');

    // Auto-hide after 4 seconds, unless the message stands until the next one
    clearTimeout(hideMessageTimer);
    if (keep) return;
    hideMessageTimer = setTimeout(() => {
        toast.textContent = '';
    }, 4000);
}

function hideMessage() {
    clearTimeout(hideMessageTimer);
    document.getElementById('message-toast').textContent = '';
}

// Reset and manual value are applied after a running reading, and only then does the server answer
async function postAfterReading(url, options = {}) {
    const waiting = setTimeout(
        () => showMessage('Waiting for the running reading to finish', 'info', true), 1000);
    try {
        const response = await fetch(url, {method: 'POST', ...options});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            // applied: the change is used, but could not be stored
            throw Object.assign(new Error(data.message || `Status ${response.status}`), {applied: data.applied === true});
        }
        return data;
    } finally {
        clearTimeout(waiting);
    }
}

function toggleHaPublish() {
    const checkbox = document.getElementById('ha-publish-toggle');
    const enabled = checkbox.checked;

    fetch('/api/toggle-ha-publish?enabled=' + enabled, {
        method: 'POST'
    })
    .then(response => {
        if (!response.ok) throw new Error(`Status ${response.status}`);
        return response.json();
    })
    .then(data => {
        showMessage(enabled ? 'Readings are sent to Home Assistant.' : 'No readings are sent to Home Assistant.', 'success');
    })
    .catch(error => {
        console.error('Error toggling HA publish:', error);
        showMessage('The switch was not changed. ' + error.message, 'error');
        // Revert checkbox state on error
        checkbox.checked = !enabled;
    });
}

async function loadHaPublishState() {
    try {
        const response = await fetch('/api/status');
        if (!response.ok) throw new Error(`Status ${response.status}`);
        const data = await response.json();

        const checkbox = document.getElementById('ha-publish-toggle');
        if (checkbox && data.ha_publish_enabled !== undefined) {
            checkbox.checked = data.ha_publish_enabled;
        }
    } catch (error) {
        console.error('Error loading HA publish status:', error);
    }
}

// The interval in use. A value that is not on offer gets its own entry instead of being changed silently
function showRefreshInterval(refresh) {
    if (!refresh) return;
    const select = document.getElementById('refresh-interval');
    if (![...select.options].some((option) => Number(option.value) === refresh.seconds)) {
        const option = document.createElement('option');
        option.value = refresh.seconds;
        option.textContent = `${refresh.seconds} seconds`;
        select.add(option, [...select.options].find((other) => Number(other.value) > refresh.seconds) || null);
    }
    select.value = refresh.seconds;
    select.dataset.saved = refresh.seconds;
    document.getElementById('refresh-unusable').hidden = refresh.usable;
}

// Settings in the file that the service cannot use. The editor does not save any, but the file can be edited elsewhere
function showUnusable(messages) {
    const items = (messages || []).map((message) => {
        const item = document.createElement('li');
        item.textContent = message;
        return item;
    });
    document.getElementById('unusable-settings-list').replaceChildren(...items);
    document.getElementById('unusable-settings').hidden = !items.length;
}

async function setRefreshInterval() {
    const select = document.getElementById('refresh-interval');
    const back = () => { select.value = select.dataset.saved; };
    if (hasUnsavedChanges) { // the setting is a line of the same file
        back();
        showMessage('Save or reload config.yaml first: it has unsaved changes.', 'error');
        return;
    }
    select.disabled = true;
    try {
        const seconds = Number(select.value);
        await postAfterReading('/api/config/refresh-interval', {
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({seconds})
        });
        if (!hasUnsavedChanges) await loadConfig(); // the file is another one now
        showMessage(`Home refreshes every ${seconds} seconds once it is opened again.`, 'success');
    } catch (error) {
        back();
        showMessage('The interval was not changed. ' + error.message, 'error');
    } finally {
        select.disabled = false;
    }
}

// ----- Correct the reading -----

// The reading can change while the page is open, so it is asked for when the confirmation opens
async function acceptedReading() {
    const response = await fetch('/api/accepted-reading');
    if (!response.ok) throw new Error(`Status ${response.status}`);
    return response.json();
}

// True if the user confirms. Escape and Cancel change nothing
function confirmCorrection(title, text, action) {
    const dialog = document.getElementById('correct-dialog');
    document.getElementById('correct-dialog-title').textContent = title;
    document.getElementById('correct-dialog-text').textContent = text;
    document.getElementById('correct-dialog-confirm').textContent = action;
    dialog.returnValue = '';
    return new Promise((resolve) => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true });
        dialog.showModal();
    });
}

let correcting = false;
async function correctReading(action) {
    if (correcting) return; // a second click while the first one is on its way
    correcting = true;
    try {
        await action();
    } catch (error) {
        showMessage('Error: ' + error.message, 'error', error.applied); // long, and nothing else on the page says it
    } finally {
        correcting = false;
    }
}

const setMeterValue = () => correctReading(async () => {
    const input = document.getElementById('meter-value-input');
    const entered = window.wmNumber.read(input, {min: 0, max: 999999.9999}); // the limits of the server
    if (entered === null) {
        input.focus();
        return;
    }
    const old = await acceptedReading();
    const value = entered.toFixed(old.decimals);
    const waiting = old.pending ? ' It still waits for a confirmation, which ends with this.' : '';
    const text = (old.value === null
        ? `No reading was accepted yet. It starts at ${value} ${old.unit}.`
        : `Change ${old.value} to ${value} ${old.unit}?${waiting}`) + ' The next reading is checked against the new value.';
    if (!await confirmCorrection('Set the reading?', text, 'Set reading')) return;
    const data = await postAfterReading('/api/set-value', {
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: Number(value)})
    });
    showMessage(data.message || `The reading is set to ${value} ${old.unit}.`, 'success');
    input.value = '';
});

const resetReadings = () => correctReading(async () => {
    const old = await acceptedReading();
    const text = (old.value === null
        ? 'No reading was accepted yet. The collected history is deleted.'
        : `The reading ${old.value} ${old.unit} and its history are forgotten.`) +
        ' The first value then counts when three readings in a row agree, or when you enter it here.';
    if (!await confirmCorrection('Reset the reading?', text, 'Reset reading')) return;
    const data = await postAfterReading('/api/reset');
    showMessage(data.message || 'The reading was reset.', 'success');
});

document.getElementById('ha-publish-toggle').addEventListener('change', toggleHaPublish);
document.getElementById('refresh-interval').addEventListener('change', setRefreshInterval);
document.getElementById('reload-config-btn').addEventListener('click', loadConfig);
document.getElementById('save-btn').addEventListener('click', saveConfig);
document.getElementById('reset-value-btn').addEventListener('click', resetReadings);
document.getElementById('set-value-form').addEventListener('submit', (event) => {
    event.preventDefault();
    setMeterValue();
});

// Warn before leaving with unsaved changes
window.addEventListener('beforeunload', (e) => {
    if (hasUnsavedChanges) {
        e.preventDefault();
        e.returnValue = '';
    }
});
