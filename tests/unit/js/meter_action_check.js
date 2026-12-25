'use strict';
// Behavior check for reset and manual value in watermeter/static/config-editor.js: the page says that it waits.
// Usage: node meter_action_check.js <path to config-editor.js>

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const settle = () => new Promise((resolve) => setImmediate(resolve));

async function run(action, answer) {
    const elements = {};
    const makeElement = () => ({
        value: '12.5', textContent: '', className: '', style: {}, dataset: {},
        classList: { add() {}, remove() {}, toggle() {} },
        addEventListener() {}, appendChild() {}, querySelector: () => null, querySelectorAll: () => [],
    });
    const element = (id) => (elements[id] = elements[id] || makeElement());
    const timers = new Map();
    let nextTimer = 1;
    const calls = [];
    let respond;
    const context = vm.createContext({
        console: { log() {}, error() {}, warn() {} },
        confirm: () => true,
        setTimeout: (fn, ms) => (timers.set(nextTimer, { fn, ms }), nextTimer++),
        clearTimeout: (id) => timers.delete(id),
        window: { addEventListener() {} },
        document: {
            getElementById: element, createElement: makeElement, addEventListener() {},
            querySelector: () => null, querySelectorAll: () => [],
            head: makeElement(), body: makeElement(), documentElement: makeElement(),
        },
        fetch: (url, options) => {
            calls.push([url, options.method]);
            return new Promise((resolve) => { respond = resolve; });
        },
    });
    vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
    timers.clear();
    calls.length = 0;
    const fire = (ms) => {
        for (const [id, timer] of [...timers]) {
            if (timer.ms === ms) { timers.delete(id); timer.fn(); }
        }
    };
    const toast = element('message-toast');

    vm.runInContext(`showMessage('older', 'success'); ${action}()`, context);
    fire(1000);
    assert.ok(toast.textContent.includes('Waiting for the running reading'), toast.textContent);
    fire(4000);
    assert.ok(toast.textContent.includes('Waiting for the running reading'), 'the message has to stand while the page waits');

    respond(answer);
    await settle();
    await settle();
    fire(1000);
    const shown = [toast.textContent, toast.className];
    fire(4000);
    assert.strictEqual(toast.textContent, '');
    return { calls, shown };
}

(async () => {
    const ok = { ok: true, status: 200, json: async () => ({ message: 'Done' }) };
    for (const [action, url] of [['resetReadings', '/api/reset'], ['setMeterValue', '/api/set-value']]) {
        let result = await run(action, ok);
        assert.deepStrictEqual(result.calls, [[url, 'POST']]);
        assert.deepStrictEqual(result.shown, ['Done', 'wm-status wm-toast']);
        result = await run(action, { ok: false, status: 500, json: async () => ({}) });
        assert.deepStrictEqual(result.shown, ['Error: Status 500', 'wm-status wm-toast fault']);
    }
    console.log('meter actions: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
