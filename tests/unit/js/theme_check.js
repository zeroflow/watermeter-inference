'use strict';
// Behavior check for the inline script of _theme.html (read from stdin) and the theme choice in static/account.js.
// Usage: node theme_check.js <account.js> < theme-script

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const themeScript = fs.readFileSync(0, 'utf8');
const accountScript = fs.readFileSync(process.argv[2], 'utf8');

function open(stored, { blocked = false } = {}) {
    const attributes = { 'data-theme': 'auto' };
    const radios = ['auto', 'light', 'dark'].map((value) => ({ value, checked: false, listeners: {} }));
    for (const radio of radios) radio.addEventListener = (type, handler) => { radio.listeners[type] = handler; };
    const section = { hidden: true, querySelectorAll: () => radios };
    const storage = {
        getItem() { if (blocked) throw new Error('SecurityError'); return stored; },
        setItem(key, value) {
            if (blocked) throw new Error('SecurityError');
            assert.strictEqual(key, 'theme');
            stored = value;
        },
    };
    const context = vm.createContext({
        localStorage: storage,
        document: {
            documentElement: {
                setAttribute: (name, value) => { attributes[name] = value; },
                getAttribute: (name) => attributes[name],
            },
            getElementById: (id) => (id === 'theme-section' ? section : null),
        },
    });
    vm.runInContext(themeScript, context);
    const applied = attributes['data-theme'];
    vm.runInContext(accountScript, context);
    return {
        applied,
        section,
        checked: () => radios.filter((radio) => radio.checked).map((radio) => radio.value),
        choose(value) {
            for (const radio of radios) radio.checked = radio.value === value;
            radios.find((radio) => radio.value === value).listeners.change();
            return { stored, theme: attributes['data-theme'] };
        },
    };
}

// Values that the button in the old navigation stored
for (const theme of ['auto', 'light', 'dark']) {
    const page = open(theme);
    assert.strictEqual(page.applied, theme);
    assert.deepStrictEqual(page.checked(), [theme]);
    assert.strictEqual(page.section.hidden, false);
}
assert.strictEqual(open(null).applied, 'auto');
assert.deepStrictEqual(open(null).checked(), ['auto']);
assert.strictEqual(open('unknown').applied, 'auto');
assert.deepStrictEqual(open('unknown').checked(), ['auto']);
assert.deepStrictEqual(open('dark').choose('light'), { stored: 'light', theme: 'light' });
assert.deepStrictEqual(open('dark').choose('auto'), { stored: 'auto', theme: 'auto' });

// Storage switched off in the browser: the choice holds for this page
const blocked = open('dark', { blocked: true });
assert.strictEqual(blocked.applied, 'auto');
assert.strictEqual(blocked.choose('dark').theme, 'dark');

console.log('theme: all checks passed');
