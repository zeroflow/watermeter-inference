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
console.log('model list: all checks passed');
