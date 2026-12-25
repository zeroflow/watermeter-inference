'use strict';
// Behavior check for watermeter/static/explore.js: a refused confirmation of an expired preview or scan hides the
// outdated result and its button, and leaves a message that stays. Other errors keep the result.

const assert = require('assert');
const { load } = require('./fake_dom');

async function confirm(action, kind, status) {
    const requests = [];
    const page = load(['explore.js'], {
        selected: { 'input[name="explore-type"]:checked': { value: 'arrows' } }, // changed since the search
        selectedAll: { '#mislabel-grid input': [{ checked: true, value: '/a.jpg' }, { checked: false, value: '/b.jpg' }] },
        fetch: async (url, options) => {
            requests.push([url, JSON.parse(options.body)]);
            return { ok: false, status, json: async () => ({ success: false, message: 'Do it again.' }) };
        },
    });
    page.run("mislabelType = 'digits'; pruneType = 'digits'; pruneCount = 3;");
    await page.run(`${action}()`);
    assert.strictEqual(requests.length, 1);
    assert.strictEqual(requests[0][1].type, 'digits', 'the confirmation must be for the type that was searched');
    if (kind === 'mislabel') assert.deepStrictEqual([...requests[0][1].selected], ['/a.jpg']);
    assert.strictEqual(page.byId(`${kind}-confirm-btn`).disabled, false);
    return page.byId;
}

(async () => {
    for (const [action, kind] of [['confirmPrune', 'prune'], ['confirmMislabels', 'mislabel']]) {
        const expired = await confirm(action, kind, 409);
        assert.strictEqual(expired(`${kind}-results`).hidden, true, `${kind}: outdated result still shown`);
        assert.ok(expired(`${kind}-status`).textContent.includes('Do it again.'));
        assert.ok(expired(`${kind}-status`).className.includes('fault'));

        const failed = await confirm(action, kind, 500);
        assert.strictEqual(failed(`${kind}-results`).hidden, false);
        assert.ok(failed('message').textContent.includes('Do it again.'));
    }
    console.log('expired results: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
