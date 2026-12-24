'use strict';
// Behavior check for the model list of watermeter/static/training.js.
// Usage: node model_list_check.js <path to training.js> <path to a model's metadata.json>

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const [sourcePath, metadataPath] = process.argv.slice(2);
const elements = {};
const makeElement = () => ({
    value: '', innerHTML: '', style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
    addEventListener() {}, querySelectorAll: () => [], querySelector: () => null,
});
const context = vm.createContext({
    console,
    localStorage: { getItem: () => null, setItem() {} },
    window: { addEventListener() {} },
    document: {
        getElementById: (id) => (elements[id] = elements[id] || makeElement()),
        querySelectorAll: () => [],
        querySelector: () => null,
        addEventListener() {},
    },
});
vm.runInContext(fs.readFileSync(sourcePath, 'utf8'), context);

const model = { ...JSON.parse(fs.readFileSync(metadataPath, 'utf8')), id: 'bootstrap' };
assert.strictEqual(model.architecture, undefined, 'the check needs a model without a timm name');
context.model = model;
for (const column of ['accuracy', 'arch']) {
    vm.runInContext(`sortColumn = '${column}'; allModels = { digits: [model, { ...model, id: 'trained', `
        + "architecture: 'resnet18' }], arrows: [] }; renderModels();", context);
    const html = elements['models-container'].innerHTML;
    assert.ok(html.includes('>bootstrap</td>') && html.includes('>trained</td>'), html);
    assert.ok(html.includes('ResNet-18'), html);
    assert.ok(!html.includes('undefined'), html);
}
console.log('model list: all checks passed');
