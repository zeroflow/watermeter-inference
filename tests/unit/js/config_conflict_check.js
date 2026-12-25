'use strict';
// Behavior check for watermeter/static/config-editor.js: a refused save keeps the text, Reload asks before it goes.
// Usage: node config_conflict_check.js <path to config-editor.js>

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const elements = {};
const makeElement = () => ({
    value: '', textContent: '', className: '', style: {}, dataset: {},
    classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {},
    children: [], replaceChildren(...items) { this.children = items; },
    addEventListener() {}, appendChild() {}, querySelector: () => null, querySelectorAll: () => [],
});
const element = (id) => (elements[id] = elements[id] || makeElement());
const timers = [];
const saves = [];
let answers = [];
let discard = false;
const context = vm.createContext({
    console: { log() {}, error() {}, warn() {} },
    confirm: () => discard,
    setTimeout: (fn, ms) => timers.push({ fn, ms }),
    clearTimeout: (id) => { if (id) timers[id - 1] = null; },
    window: { addEventListener() {} },
    document: {
        getElementById: element, createElement: makeElement, addEventListener() {},
        querySelector: () => null, querySelectorAll: () => [],
        head: makeElement(), body: makeElement(), documentElement: makeElement(),
    },
    fetch: async (url, options) => {
        if (url === '/api/config/save') saves.push(JSON.parse(options.body));
        const answer = url.startsWith('/api/config') ? answers.shift() : {};
        return { ok: true, status: 200, json: async () => answer };
    },
});
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
const run = (code) => vm.runInContext(code, context);
const type = (text) => run(`editor.setValue(${JSON.stringify(text)}); trackChanges()`);

(async () => {
    run('initPlainEditor()');  // the text field for browsers without the CDN uses the same functions
    answers = [{ success: true, content: 'a: 1', version: 'v1' }];
    await run('loadConfig()');

    type('a: 2');
    answers = [{ success: true, message: 'saved', version: 'v2' }];
    await run('saveConfig()');
    type('a: 3');
    answers = [{ success: false, conflict: true, message: 'changed somewhere else' }];
    await run('saveConfig()');
    assert.deepStrictEqual(saves.map((s) => s.version), ['v1', 'v2']);
    assert.strictEqual(run('editor.getValue()'), 'a: 3');
    timers.forEach((timer) => timer && timer.ms === 4000 && timer.fn());
    assert.ok(element('message-toast').textContent.includes('changed somewhere else'), 'the conflict has to stay visible');
    assert.ok(element('message-toast').className.includes('fault'));

    await run('loadConfig()');  // not confirmed
    assert.strictEqual(run('editor.getValue()'), 'a: 3');
    discard = true;
    answers = [{ success: true, content: 'a: 9', version: 'v9' }];
    await run('loadConfig()');
    assert.strictEqual(run('editor.getValue()'), 'a: 9');
    assert.strictEqual(element('message-toast').textContent, '');
    type('a: 10');
    answers = [{ success: true, message: 'saved', version: 'v10' }];
    await run('saveConfig()');
    assert.strictEqual(saves[2].version, 'v9');

    // Settings that the service cannot use: named after loading, gone after a save, and a refusal stays visible
    const listed = () => element('unusable-settings-list').children.map((item) => item.textContent);
    answers = [{ success: true, content: 'a: 1', version: 'v11', unusable: ['b.c cannot be used.'] }];
    await run('loadConfig()');
    assert.deepStrictEqual(listed(), ['b.c cannot be used.']);
    assert.strictEqual(element('unusable-settings').hidden, false);
    type('a: x');
    answers = [{ success: false, unusable: true, message: 'cannot be used: a' }];
    await run('saveConfig()');
    timers.forEach((timer) => timer && timer.ms === 4000 && timer.fn());
    assert.ok(element('message-toast').textContent.includes('cannot be used: a'));
    assert.strictEqual(run('editor.getValue()'), 'a: x');
    assert.deepStrictEqual(listed(), ['b.c cannot be used.']);
    type('a: 2');
    answers = [{ success: true, message: 'saved', version: 'v12', unusable: [] }];
    await run('saveConfig()');
    assert.deepStrictEqual(listed(), []);
    assert.strictEqual(element('unusable-settings').hidden, true);
    console.log('config conflict: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
