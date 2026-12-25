'use strict';
// Behavior check for watermeter/static/number.js and time.js.
// Usage: TZ=<zone> node number_time_check.js <number.js> <time.js> <expected text of 2026-12-24T15:13:58.876235+00:00>

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const byId = {};
function element(id, attributes = {}) {
    const el = {
        id, value: '', textContent: '',
        getAttribute: (name) => (name in attributes ? attributes[name] : null),
        setAttribute: (name, value) => { attributes[name] = value; },
        removeAttribute: (name) => { delete attributes[name]; },
        insertAdjacentElement(where, other) {
            assert.strictEqual(where, 'afterend');
            byId[other.id] = other;
            other.parentNode = { removeChild: (child) => { delete byId[child.id]; } };
        },
        attributes,
    };
    return el;
}
const times = [];
const listeners = {};
const window = {};
const context = vm.createContext({
    window,
    document: {
        getElementById: (id) => byId[id] || null,
        createElement: () => element(''),
        querySelectorAll: () => times,
        addEventListener: (name, fn) => { listeners[name] = fn; },
    },
});
for (const script of process.argv.slice(2, 4)) vm.runInContext(fs.readFileSync(script, 'utf8'), context);

const { parse, read } = window.wmNumber;
for (const [text, value] of [
    ['12.5', 12.5], ['12,5', 12.5], [' 0,0003 ', 0.0003], ['7', 7], ['0', 0], ['.5', 0.5], [',5', 0.5], ['-1,5', -1.5],
    ['1,234', 1.234],
]) assert.strictEqual(parse(text), value, text);
for (const text of ['', ' ', '12.3.4', '1.234,5', '1,234.5', '1 234', "1'234", '12.', '1e-3', '0x10', 'abc', '5 m', '--1',
    'NaN', 'Infinity', '9'.repeat(400)]) assert.strictEqual(parse(text), null, text);

// An invalid field is marked and explained once; the explanation goes away with the next valid input
const input = element('rate', { 'aria-describedby': 'rate-hint' });
input.value = '12.3.4';
assert.strictEqual(read(input), null);
assert.strictEqual(read(input), null);
assert.deepStrictEqual(input.attributes, { 'aria-describedby': 'rate-hint rate-error', 'aria-invalid': 'true' });
assert.ok(byId['rate-error'].textContent.length > 0);
input.value = '0,5';
assert.strictEqual(read(input, { min: 0, max: 1 }), 0.5);
assert.deepStrictEqual(input.attributes, { 'aria-describedby': 'rate-hint' });
assert.strictEqual(byId['rate-error'], undefined);
for (const [value, limit] of [['-0,1', '0'], ['1,1', '1']]) {
    input.value = value;
    assert.strictEqual(read(input, { min: 0, max: 1 }), null);
    assert.ok(byId['rate-error'].textContent.includes(limit));
}

const { format } = window.wmTime;
const expected = process.argv[4];
for (const iso of ['2026-12-24T15:13:58.876235+00:00', '2026-12-24T15:13:58Z', '2026-12-24T20:43:58+05:30',
    '2026-12-24T08:13:58-0700']) assert.strictEqual(format(iso), expected, iso);
for (const iso of ['', '2026-12-24', '2026-12-24T15:13:58', '2026-13-24T15:13:58Z', 'yesterday']) {
    assert.strictEqual(format(iso), null, iso);
}
const known = element('', { datetime: '2026-12-24T15:13:58+00:00' });
const unknown = element('', { datetime: '2026-12-24T15:13:58' });
known.textContent = unknown.textContent = 'fallback';
times.push(known, unknown);
for (const event of ['DOMContentLoaded', 'htmx:afterSwap']) {
    known.textContent = 'fallback';
    listeners[event]();
    assert.deepStrictEqual([known.textContent, unknown.textContent], [expected, 'fallback'], event);
}
console.log('number.js and time.js: all checks passed');
