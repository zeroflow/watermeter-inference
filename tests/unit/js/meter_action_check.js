'use strict';
// Behavior check for correcting the reading in watermeter/static/config-editor.js: the confirmation names both values,
// declining changes nothing, and the page says that it waits for a running reading.
// Usage: node meter_action_check.js <path to config-editor.js>

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const settle = async () => { for (let i = 0; i < 10; i++) await new Promise((resolve) => setImmediate(resolve)); };
const READING = { value: '12.3000', decimals: 4, unit: 'm³', pending: false, suggested: '12.3000', suggested_from: 'value' };

/** typed: null leaves the field as the page filled it. */
async function open({ typed = '12.5', reading = READING, answer = true } = {}) {
    const elements = {};
    const makeElement = () => ({
        value: '', textContent: '', className: '', style: {}, dataset: {}, attributes: {},
        classList: { add() {}, remove() {}, toggle() {} },
        setAttribute(name, value) { this.attributes[name] = value; },
        getAttribute(name) { return this.attributes[name] || null; },
        removeAttribute(name) { delete this.attributes[name]; },
        insertAdjacentElement(where, other) { elements[other.id] = other; },
        handlers: {}, addEventListener(name, handler) { this.handlers[name] = handler; }, appendChild() {}, focus() {}, querySelector: () => null, querySelectorAll: () => [],
    });
    const element = (id) => (elements[id] = elements[id] || makeElement());
    const timers = new Map();
    let nextTimer = 1;
    const calls = [];
    const page = { calls, element, opened: 0, respond: null, exists: (id) => id in elements };
    const window = { addEventListener() {} };
    const context = vm.createContext({
        console: { log() {}, error() {}, warn() {} },
        setTimeout: (fn, ms) => (timers.set(nextTimer, { fn, ms }), nextTimer++),
        clearTimeout: (id) => timers.delete(id),
        window,
        document: {
            getElementById: (id) => (id.endsWith('-error') ? elements[id] || null : element(id)),
            createElement: makeElement, addEventListener() {},
            querySelector: () => null, querySelectorAll: () => [],
            head: makeElement(), body: makeElement(), documentElement: makeElement(),
        },
        fetch: (url, options = {}) => {
            if (url === '/api/accepted-reading') return Promise.resolve({ ok: true, status: 200, json: async () => reading });
            calls.push([url, options.method, options.body ? JSON.parse(options.body) : null]);
            return new Promise((resolve) => { page.respond = resolve; });
        },
    });
    const script = process.argv[2];
    vm.runInContext(fs.readFileSync(path.join(path.dirname(script), 'number.js'), 'utf8'), context);
    vm.runInContext(fs.readFileSync(path.join(path.dirname(script), 'meter-value.js'), 'utf8'), context);
    vm.runInContext(fs.readFileSync(script, 'utf8'), context);
    timers.clear();
    calls.length = 0;
    const field = Object.assign(element('meter-value-input'), { id: 'meter-value-input' });
    if (!answer) field.value = typed; // typed before the page knows the value
    if (!answer) field.handlers.input();
    await settle();
    page.filled = field.value;
    if (typed !== null) field.value = typed;
    const dialog = element('correct-dialog');
    dialog.addEventListener = (name, handler) => { dialog.onclose = handler; };
    dialog.showModal = () => { page.opened += 1; };
    page.close = async (answer) => { dialog.returnValue = answer; dialog.onclose(); await settle(); };
    page.text = () => element('correct-dialog-text').textContent;
    page.toast = element('message-toast');
    page.run = async (code) => { vm.runInContext(code, context); await settle(); };
    page.fire = (ms) => {
        for (const [id, timer] of [...timers]) {
            if (timer.ms === ms) { timers.delete(id); timer.fn(); }
        }
    };
    return page;
}

async function waits(action, answer) {
    const page = await open();
    await page.run(`showMessage('older', 'success'); ${action}()`);
    await page.close('confirm');
    page.fire(1000);
    assert.ok(page.toast.textContent.includes('Waiting for the running reading'), page.toast.textContent);
    page.fire(4000);
    assert.ok(page.toast.textContent.includes('Waiting for the running reading'), 'the message has to stand while the page waits');

    page.respond(answer);
    await settle();
    page.fire(1000);
    const shown = [page.toast.textContent, page.toast.className];
    page.fire(4000);
    assert.strictEqual(page.toast.textContent, '');
    return { calls: page.calls.map(([url, method]) => [url, method]), shown };
}

async function entry(typed, sent, shown) {
    const page = await open({ typed });
    await page.run('setMeterValue()');
    assert.strictEqual(page.opened, 1, typed);
    assert.ok(page.text().includes('12.3000') && page.text().includes(shown), page.text());
    assert.match(page.text(), /next reading is checked against the new value/);
    assert.deepStrictEqual(page.calls, [], 'nothing is sent before the confirmation');
    await page.close('confirm');
    assert.deepStrictEqual(page.calls, [['/api/set-value', 'POST', { value: sent }]]);
}

(async () => {
    const ok = { ok: true, status: 200, json: async () => ({ message: 'Done' }) };
    for (const [action, url] of [['resetReadings', '/api/reset'], ['setMeterValue', '/api/set-value']]) {
        let result = await waits(action, ok);
        assert.deepStrictEqual(result.calls, [[url, 'POST']]);
        assert.deepStrictEqual(result.shown, ['Done', 'wm-status wm-toast']);
        result = await waits(action, { ok: false, status: 500, json: async () => ({}) });
        assert.deepStrictEqual(result.shown, ['Error: Status 500', 'wm-status wm-toast fault']);

        const unstored = await open();  // used, but not stored: the message stands, so that it can be read
        await unstored.run(`${action}()`);
        await unstored.close('confirm');
        unstored.respond({ ok: false, status: 500, json: async () => ({ applied: true, message: 'Set, but not stored' }) });
        await settle();
        unstored.fire(4000);
        assert.deepStrictEqual([unstored.toast.textContent, unstored.toast.className],
            ['Error: Set, but not stored', 'wm-status wm-toast fault']);

        for (const answer of ['cancel', '']) {  // the button, and Escape
            const page = await open();
            await page.run(`${action}()`);
            await page.close(answer);
            assert.deepStrictEqual(page.calls, [], `${action} after "${answer}"`);
            assert.strictEqual(page.element('meter-value-input').value, '12.5', 'the entry stays');
        }
    }

    await entry('12.5', 12.5, '12.5000');
    await entry('12,5', 12.5, '12.5000');
    await entry(' 12,34567 ', 12.3457, '12.3457');  // what is shown is what is sent

    for (const typed of ['', 'abc', '1.234,5', '-1', '1000000']) {
        const page = await open({ typed });
        await page.run('setMeterValue()');
        assert.strictEqual(page.opened, 0, typed);
        assert.deepStrictEqual(page.calls, []);
        assert.strictEqual(page.element('meter-value-input').attributes['aria-invalid'], 'true', typed);
        assert.ok(page.exists('meter-value-input-error'));
    }

    const none = { ...READING, value: null, suggested: '', suggested_from: '' };
    let page = await open({ reading: none });
    await page.run('setMeterValue()');
    assert.match(page.text(), /No reading was accepted yet.*12\.5000/);
    page = await open({ reading: none });
    await page.run('resetReadings()');
    assert.match(page.text(), /No reading was accepted yet/);
    page = await open();
    await page.run('resetReadings()');
    assert.match(page.text(), /12\.3000.*three readings in a row agree/);
    page = await open({ reading: { ...READING, pending: true } });
    await page.run('setMeterValue()');
    assert.match(page.text(), /waits for a confirmation/);

    // What the field starts with
    const refused = { ...READING, suggested: '12.2000', suggested_from: 'reading' };
    for (const [reading, filled, hint] of [[READING, '12.3000', /stored value/], [refused, '12.2000', /camera read/], [none, '', /Type the number/]]) {
        page = await open({ reading, typed: null });
        assert.strictEqual(page.filled, filled);
        assert.match(page.element('meter-value-hint').textContent, hint);
    }
    page = await open({ reading: refused, typed: '7', answer: false });
    assert.strictEqual(page.filled, '7', 'what was typed first stays');
    page = await open({ reading: refused, typed: null });
    await page.run('setMeterValue()');
    assert.match(page.text(), /Change 12\.3000 to 12\.2000.*exactly what the camera read/);
    page = await open({ typed: null });
    await page.run('setMeterValue()');
    assert.match(page.text(), /12\.3000 m³ is stored already\. Set it again\?/);
    page = await open({ reading: refused, typed: '12.21' });
    await page.run('setMeterValue()');
    assert.doesNotMatch(page.text(), /exactly what the camera read/);
    console.log('meter actions: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
