'use strict';
// Behavior check for watermeter/static/mqtt-config.js: why the service is not connected, also after a save.

const assert = require('assert');
const { load } = require('./fake_dom');

const REFUSED = { connected: false, problem: 'The broker refused the login.' };
const TRYING = { connected: false, problem: null };
const CONNECTED = { connected: true, problem: null };

async function show(answers, broker = 'broker.example') {
    const timers = [];
    let asked = 0;
    const page = load(['mqtt-config.js'], {
        setMqttState() {},
        setTimeout: (run) => timers.push(run),
        fetch: async () => {
            const connection = answers[Math.min(asked, answers.length - 1)];
            asked += 1;
            return { ok: true, json: async () => ({ mqtt: { broker }, connection }) };
        },
    });
    const line = page.byId('mqtt-connection');
    await page.run('MqttConfig.loadConfig()');
    return { line, asked: () => asked, next: async () => { timers.shift()(); await new Promise(setImmediate); }, waiting: () => timers.length };
}

/** A server that keeps the settings like the real one: only the sections and keys that are sent change. */
async function setup({ setupMode = true, broker = '192.168.x.x', mode = 'mqtt', refuse = false } = {}) {
    const stored = {
        mqtt: { broker, port: 1883, username: 'u' },
        trigger: { mode, cyclic_interval: 420 },
        homeassistant: { enabled: true, publish_topic: 't' },
    };
    const page = { sent: [], states: [], saved: [], asked: 0, stored, confirm: true };
    const radios = ['mqtt', 'cyclic', 'both'].map((value) => ({ value, type: 'radio', checked: false, addEventListener() {} }));
    const view = load(['mqtt-config.js'], {
        setupMode,
        confirm: () => { page.asked += 1; return page.confirm; },
        selectedAll: { 'input[name="trigger-mode"]': radios },
        setMqttState: (state) => page.states.push(state),
        stepSaved: (step) => page.saved.push(step),
        fetch: async (url, options = {}) => {
            if (options.method === 'POST') {
                const body = JSON.parse(options.body);
                page.sent.push(body);
                if (refuse) return { ok: false, json: async () => ({ success: false, message: 'read-only' }) };
                Object.entries(body).forEach(([section, values]) => Object.assign(stored[section], values));
                return { ok: true, json: async () => ({ success: true }) };
            }
            return { ok: true, json: async () => ({ ...stored, connection: TRYING }) };
        },
    });
    await view.run('MqttConfig.loadConfig()');
    return Object.assign(page, { ...view, offered: () => !view.byId('mqtt-skip').hidden, last: () => page.states[page.states.length - 1] });
}

async function skipping() {
    let page = await setup();
    assert.ok(page.offered() && !page.last().done);
    await page.run('MqttConfig.skip()');
    assert.deepStrictEqual(page.sent, [{ trigger: { mode: 'cyclic' }, homeassistant: { enabled: false } }]);
    assert.strictEqual(page.stored.trigger.cyclic_interval, 420, 'the stored interval stays');
    assert.deepStrictEqual(page.saved, ['mqtt']);
    assert.ok(page.last().done && !page.offered() && !page.byId('setup-without-mqtt').hidden);
    assert.match(page.last().text, /^Left out\..*Select Change to set up MQTT/);

    page = await setup({ broker: 'broker.example' });
    assert.ok(!page.offered() && page.last().done, 'a stored broker is no question');
    page = await setup({ setupMode: false, mode: 'cyclic' });
    assert.ok(!page.offered() && page.last().done, 'an install that reads without a broker');
    page = await setup({ mode: 'cyclic' });
    assert.ok(page.offered(), 'the first setup asks once');

    page = await setup({ refuse: true });
    await page.run('MqttConfig.skip()');
    assert.deepStrictEqual([page.saved, page.offered()], [[], true]);
    assert.match(page.byId('mqtt-skip-result').textContent, /was not left out: read-only/);

    page = await setup();
    page.byId('mqtt-broker').value = 'typed.example';
    page.confirm = false;
    await page.run('MqttConfig.skip()');
    assert.deepStrictEqual([page.asked, page.sent], [1, []], 'typed settings are not dropped silently');
}

(async () => {
    let page = await show([REFUSED]);
    assert.deepStrictEqual([page.line.hidden, page.line.textContent], [false, 'MQTT is not connected. The broker refused the login.']);
    assert.strictEqual(page.waiting(), 0);

    page = await show([CONNECTED]);
    assert.deepStrictEqual([page.line.hidden, page.line.textContent, page.waiting()], [true, '', 0]);

    // After a save the answer of the broker comes a moment later
    page = await show([TRYING, TRYING, REFUSED]);
    assert.strictEqual(page.line.hidden, true, 'nothing is claimed before there is an answer');
    await page.next();
    await page.next();
    assert.strictEqual(page.line.hidden, false);
    assert.strictEqual(page.waiting(), 0);

    page = await show([TRYING]);
    while (page.waiting()) await page.next();
    assert.strictEqual(page.asked(), 11, 'the page does not ask forever');

    page = await show([{ connected: false, problem: 'No MQTT broker is set.' }], '');
    assert.deepStrictEqual([page.line.hidden, page.waiting()], [true, 0], 'an install without a broker');
    await skipping();
    console.log('mqtt connection: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
