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
        document.getElementById('loading-overlay').classList.add('hidden');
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

    // Determine theme based on current data-theme
    const currentTheme = document.documentElement.getAttribute('data-theme');
    const isDark = currentTheme === 'dark' ||
                  (currentTheme === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const monacoTheme = isDark ? 'vs-dark' : 'vs';

    // Create editor
    editor = monaco.editor.create(document.getElementById('editor'), {
        value: '# Loading config...',
        language: 'yaml',
        theme: monacoTheme,
        automaticLayout: true,
        minimap: { enabled: true },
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

    // Listen for theme changes and update Monaco editor
    const observer = new MutationObserver((mutations) => {
        mutations.forEach((mutation) => {
            if (mutation.type === 'attributes' && mutation.attributeName === 'data-theme') {
                const newTheme = document.documentElement.getAttribute('data-theme');
                const newIsDark = newTheme === 'dark' ||
                                 (newTheme === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
                monaco.editor.setTheme(newIsDark ? 'vs-dark' : 'vs');
            }
        });
    });
    observer.observe(document.documentElement, { attributes: true });

    // Track changes
    editor.onDidChangeModelContent(trackChanges);

    // Keyboard shortcuts
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
        saveConfig();
    });
}

function updateStatus() {
    const statusEl = document.getElementById('editor-status');
    const saveBtn = document.getElementById('save-btn');

    if (hasUnsavedChanges) {
        statusEl.textContent = 'Unsaved changes';
        statusEl.className = 'editor-status unsaved';
        saveBtn.disabled = false;
    } else {
        statusEl.textContent = 'Saved';
        statusEl.className = 'editor-status saved';
        saveBtn.disabled = true;
    }
}

async function loadConfig() {
    if (!editor) return; // still loading; the config follows
    if (hasUnsavedChanges && !confirm('Discard your unsaved changes and load the current configuration?')) return;
    try {
        const statusEl = document.getElementById('editor-status');
        statusEl.textContent = 'Loading...';
        statusEl.className = 'editor-status';

        const response = await fetch('/api/config');
        const data = await response.json();

        if (data.success) {
            editor.setValue(data.content);
            originalContent = editor.getValue(); // both editors may normalize line endings
            loadedVersion = data.version;
            hideMessage(); // a conflict is solved now
            hasUnsavedChanges = false;
            updateStatus();
        } else {
            showMessage('Error loading config: ' + data.message, 'error');
            statusEl.textContent = 'Error loading';
            statusEl.className = 'editor-status error';
        }
    } catch (error) {
        console.error('Error loading config:', error);
        showMessage('Error loading config: ' + error.message, 'error');
    }
}

async function saveConfig() {
    if (!hasUnsavedChanges) return;

    const saveBtn = document.getElementById('save-btn');
    const statusEl = document.getElementById('editor-status');

    try {
        saveBtn.disabled = true;
        saveBtn.textContent = 'Saving...';
        saveBtn.classList.add('saving');
        statusEl.textContent = 'Saving...';
        statusEl.className = 'editor-status';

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
            hasUnsavedChanges = false;
            updateStatus();
            showMessage(data.message, 'success');
        } else {
            showMessage('Error: ' + data.message, 'error', data.conflict); // a conflict stays until Reload
            statusEl.textContent = 'Save failed';
            statusEl.className = 'editor-status error';
        }
    } catch (error) {
        console.error('Error saving config:', error);
        showMessage('Error saving config: ' + error.message, 'error');
        statusEl.textContent = 'Save failed';
        statusEl.className = 'editor-status error';
    } finally {
        saveBtn.textContent = 'Save Config';
        saveBtn.classList.remove('saving');
        if (hasUnsavedChanges) {
            saveBtn.disabled = false;
        }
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
        () => showMessage('Waiting for the running reading to finish…', 'info', true), 1000);
    try {
        const response = await fetch(url, {method: 'POST', ...options});
        if (!response.ok) throw new Error(`Status ${response.status}`);
        return await response.json();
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
        showMessage(data.message || (enabled ? 'HA publishing enabled' : 'HA publishing disabled'), 'success');
    })
    .catch(error => {
        console.error('Error toggling HA publish:', error);
        showMessage('Error toggling HA publish: ' + error.message, 'error');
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

// Set meter value manually
function setMeterValue() {
    const input = document.getElementById('meter-value-input');
    const value = parseFloat(input.value);
    if (isNaN(value) || value < 0) {
        showMessage('Please enter a valid positive number', 'error');
        return;
    }
    if (!confirm(`Set meter to ${value.toFixed(4)} m³?`)) return;
    postAfterReading('/api/set-value', {
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({value: value})
    })
    .then(data => {
        showMessage(data.message || `Meter set to ${value.toFixed(4)} m³`, 'success');
        input.value = '';
    })
    .catch(error => showMessage('Error: ' + error.message, 'error'));
}

// Forget the previous value
function resetReadings() {
    if (!confirm('Reset previous value to unknown? The next reading will be accepted without plausibility check.')) return;
    postAfterReading('/api/reset')
    .then(data => showMessage(data.message || 'Reset complete', 'success'))
    .catch(error => showMessage('Error: ' + error.message, 'error'));
}

// Warn before leaving with unsaved changes
window.addEventListener('beforeunload', (e) => {
    if (hasUnsavedChanges) {
        e.preventDefault();
        e.returnValue = '';
    }
});
