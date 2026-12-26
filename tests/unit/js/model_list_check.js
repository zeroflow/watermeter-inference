'use strict';
// Behavior check for the model list of watermeter/static/training.js.
// Usage: node model_list_check.js <path to a model's metadata.json>

const assert = require('assert');
const fs = require('fs');
const { load } = require('./fake_dom');

const page = load(['training.js'], { selected: { 'input[name="model-filter"]:checked': { value: 'all' } } });
const model = { ...JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), id: 'bootstrap' };
assert.strictEqual(model.architecture, undefined, 'the check needs a model without a timm name');

function show(models, column = 'accuracy') {
    page.run(`sortColumn = '${column}'; allModels = { digits: ${JSON.stringify(models)}, arrows: [] }; renderModels();`);
    return page.byId('models-container').all('tr').slice(1);
}
const names = (rows) => rows.map((row) => row.all('b')[0].textContent);

for (const column of ['accuracy', 'arch', 'created', 'an unknown one']) {
    const rows = show([model, { ...model, id: 'trained', architecture: 'resnet18' }], column);
    assert.deepStrictEqual(names(rows).sort(), ['bootstrap', 'trained']);
    const text = page.byId('models-container').textContent;
    assert.ok(text.includes('ResNet-18'), text);
    assert.ok(!text.includes('undefined') && !text.includes('NaN'), text);
}

// Failed and archived models come last, whatever the order is
const benchmark = (accuracy) => ({ benchmark: { accuracy } });
const rows = show([
    { ...model, id: 'failed', status: 'failed', error: 'no <b>memory</b>', ...benchmark(99) },
    { ...model, id: 'archived', status: 'archived', ...benchmark(98) },
    { ...model, id: 'low', ...benchmark(80) }, { ...model, id: 'high', ...benchmark(90) },
]);
assert.deepStrictEqual(names(rows), ['high', 'low', 'archived', 'failed']);
assert.ok(rows[3].textContent.includes('Training failed: no <b>memory</b>')); // shown as text
assert.deepStrictEqual(rows[3].all('button').map((button) => button.textContent), ['Log', 'Delete']);

// A model whose metadata is damaged has nothing but its name; it can only be looked at and deleted, unless it is active
page.run("activeModels.digits = 'in use'");
const damaged = show([{ id: 'broken', model_type: 'digits', status: 'damaged' }, { id: 'in use', model_type: 'digits', status: 'damaged' }]);
damaged.forEach((row) => {
    assert.ok(row.textContent.includes('metadata.json is damaged') && !row.textContent.includes('undefined'), row.textContent);
    assert.deepStrictEqual(row.all('button').map((button) => button.textContent), ['Log', 'Delete']);
    assert.strictEqual(row.all('button')[1].disabled, names([row])[0] === 'in use');
});
page.run('activeModels.digits = null');

// Sorting works by button and is told to screen readers
const heads = page.byId('models-container').all('th').filter((head) => head.all('button').length);
assert.strictEqual(heads.length, 8);
assert.deepStrictEqual(heads.map((head) => head.attributes['aria-sort']).filter(Boolean), ['descending']);

// Start models are marked, active or not
const marked = show([{ ...model, id: 'supplied', start_model: true }, { ...model, id: 'trained', start_model: false }], 'arch');
marked.forEach((row) => assert.strictEqual(row.textContent.includes('Start model, only for collecting images'), names([row])[0] === 'supplied'));
assert.ok(!page.byId('models-container').textContent.includes('false'));

// A long list is cut, and the page says so
assert.strictEqual(show(Array.from({ length: 40 }, (_, i) => ({ ...model, id: 'm' + i }))).length, 15);
assert.strictEqual(page.byId('show-all-models').hidden, false);
assert.strictEqual(page.byId('show-all-models').textContent, 'Show all 40 models');

// What reads, and what is only selected in the config
const requests = [];
let listed;
let activated;
const used = load(['training.js'], {
    selected: { 'input[name="model-filter"]:checked': { value: 'all' } },
    fetch: async (url, options = {}) => {
        requests.push((options.method || 'GET') + ' ' + url);
        return { ok: true, status: 200, json: async () => (url.endsWith('/activate') ? activated : listed) };
    },
});
const READS = { method: 'model', problem: null };
const text = (id) => used.byId(id).textContent;
const row = (id) => used.byId('models-container').all('tr').slice(1).find((r) => r.all('b')[0].textContent === id);
const buttons = (id) => row(id).all('button').map((b) => b.textContent + (b.disabled ? ' (off)' : '')).filter((b) => !/Bench|Log|Archive/.test(b));
const state = (active, configured, readers) => {
    listed = {
        success: true, active_models: active, configured_models: configured, readers,
        models: { digits: ['d1', 'd2'].map((id) => ({ ...model, id })), arrows: ['a1', 'a2'].map((id) => ({ ...model, id })) },
    };
    return used.run('loadModels()');
};

(async () => {
    await state({ digits: 'd1', arrows: 'a1' }, { digits: 'd1', arrows: 'a1' }, { digits: READS, arrows: READS });
    assert.strictEqual(text('active-models'), 'Active: digits d1, dials a1');
    assert.strictEqual(used.byId('needle-hint').hidden, true);
    assert.deepStrictEqual(buttons('a1'), ['Active (off)', 'Delete (off)']);
    assert.deepStrictEqual(buttons('a2'), ['Activate', 'Delete']);
    assert.ok(!text('models-container').includes('not in use'));
    activated = { success: true, in_use: true, message: 'from the server' };
    await used.run("activateModel({ id: 'a2', model_type: 'arrows' })");
    assert.strictEqual(text('message'), 'a2 is active now.');

    for (const [method, name] of [['opencv', 'needle colour'], ['calibrated', 'calibrated needle']]) {
        await state({ digits: 'd1', arrows: null }, { digits: 'd1', arrows: 'a1' }, { digits: READS, arrows: { method, problem: null } });
        assert.strictEqual(text('active-models'), 'Active: digits d1, dials ' + name);
        assert.strictEqual(used.byId('needle-hint').hidden, false);
        assert.deepStrictEqual(buttons('a1'), ['Selected (off)', 'Delete (off)']);
        assert.ok(row('a1').textContent.includes('Selected, not in use'));
        assert.deepStrictEqual(buttons('a2'), ['Select', 'Delete']);
        assert.deepStrictEqual(buttons('d2'), ['Activate', 'Delete']);
    }
    activated = { success: true, in_use: false, message: 'a2 is selected. The dials are still read by the needle.' };
    requests.length = 0;
    await used.run("activateModel({ id: 'a2', model_type: 'arrows' })");
    assert.deepStrictEqual(requests, ['POST /api/models/arrows/a2/activate', 'GET /api/models']);
    assert.strictEqual(text('message'), activated.message);
    assert.ok(!used.byId('message').className.includes('fault'));

    const refused = { method: null, problem: 'the digit model d1: it has 4 outputs' };
    await state({ digits: null, arrows: 'a1' }, { digits: 'd1', arrows: 'a1' }, { digits: refused, arrows: READS });
    assert.strictEqual(text('active-models'), 'Active: dials a1. No model reads the digits. The digit model d1: it has 4 outputs.');
    assert.deepStrictEqual(buttons('d1'), ['Activate', 'Delete (off)']); // again, after it was repaired
    assert.ok(row('d1').textContent.includes('Selected, not in use'));
    activated = { success: true, in_use: false, message: 'd1 was saved, but it cannot be used.' };
    await used.run("activateModel({ id: 'd1', model_type: 'digits' })");
    assert.strictEqual(text('message'), activated.message);
    assert.ok(used.byId('message').className.includes('fault'));

    const none = { method: null, problem: null };
    await state({ digits: null, arrows: null }, { digits: 'gone', arrows: null }, { digits: none, arrows: none });
    assert.strictEqual(text('active-models'), 'No model is active. No model reads the digits. gone is selected, but its file is missing or was not loaded.');
    await state({ digits: 'd1', arrows: 'a1' }, { digits: 'd2', arrows: 'a1' }, { digits: READS, arrows: READS });
    assert.strictEqual(text('active-models'), 'Active: digits d1, dials a1. d2 is selected and is used after a restart.');
    assert.deepStrictEqual([...buttons('d1'), ...buttons('d2')], ['Active (off)', 'Delete (off)', 'Activate', 'Delete (off)']);

    console.log('model list: all checks passed');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
