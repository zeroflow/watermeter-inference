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
    console.log('mqtt connection: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
