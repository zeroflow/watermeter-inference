'use strict';
// Behavior check for watermeter/static/explore.js: a refused confirmation of an expired preview or scan hides the
// outdated result and its button, and leaves a message that stays. Other errors keep the result.
// Usage: node expired_result_check.js <path to explore.js>

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');

async function confirm(action, kind, status) {
    const elements = {};
    const element = (id) => (elements[id] = elements[id] || {
        value: 'digits', textContent: '', className: '', style: { display: 'block' }, disabled: false,
    });
    const context = vm.createContext({
        setTimeout() {},
        window: { addEventListener() {} },
        document: { getElementById: element, querySelectorAll: () => [{ dataset: { path: '/a.jpg' } }] },
        fetch: async () => ({
            ok: false, status, json: async () => ({ success: false, message: 'Do it again.' }),
        }),
    });
    vm.runInContext(source, context);
    await vm.runInContext(`${action}()`, context);
    assert.strictEqual(element(`${kind}-confirm-btn`).disabled, false);
    return element;
}

(async () => {
    for (const [action, kind] of [['confirmPrune', 'prune'], ['confirmMislabels', 'mislabel']]) {
        const expired = await confirm(action, kind, 409);
        assert.strictEqual(expired(`${kind}-results`).style.display, 'none', `${kind}: outdated result still shown`);
        assert.strictEqual(expired(`${kind}-status`).textContent, 'Do it again.');
        assert.ok(expired(`${kind}-status`).className.includes('error'));

        const failed = await confirm(action, kind, 500);
        assert.strictEqual(failed(`${kind}-results`).style.display, 'block');
        assert.strictEqual(failed('message').textContent, 'Do it again.');
    }
})().catch((error) => { console.error(error); process.exit(1); });
