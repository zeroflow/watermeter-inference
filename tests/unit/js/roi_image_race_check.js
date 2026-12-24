'use strict';
// Behavior check for overlapping image loads in watermeter/static/roi-config.js.
// Usage: node roi_image_race_check.js <path to roi-config.js>
// The page loads the image twice: at start, and once the saved rotation is known. Both orders have to work.

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');
const region = { x: 0.1, y: 0.1, width: 0.2, height: 0.2 };
const SAVED = {
    fisheye_correction: 0,
    rotation: 0,
    markers: [region, region],
    digits: { count: 1, rois: [region] },
    analogs: { count: 1, rois: [region] },
};
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

async function openPage(configFirst) {
    const images = [];
    const elements = {};
    const problems = [];
    const ctx = new Proxy({
        ellipse(x, y, radiusX, radiusY) {
            if (radiusX < 0 || radiusY < 0) throw new Error('negative ellipse radius');
        },
        measureText: () => ({ width: 10 }),
    }, { get: (target, name) => target[name] || (() => {}), set: () => true });
    const makeElement = () => ({
        value: '', innerHTML: '', textContent: '', style: {}, dataset: {},
        classList: { add() {}, remove() {}, toggle() {} },
        addEventListener() {}, querySelector: () => makeElement(), querySelectorAll: () => [],
        appendChild() {}, setAttribute() {}, getContext: () => ctx, toDataURL: () => 'data:,',
    });
    const element = (id) => (elements[id] = elements[id] || makeElement());
    let answerConfig;
    const context = vm.createContext({
        console: { log() {}, error: (...args) => problems.push(args.join(' ')) },
        setTimeout, clearTimeout,
        alert: (text) => problems.push(text),
        window: { addEventListener() {}, setupMode: false },
        document: {
            getElementById: element, createElement: makeElement, addEventListener() {},
            querySelector: () => makeElement(), querySelectorAll: () => [],
        },
        Image: class {
            constructor() { this.width = 0; this.height = 0; images.push(this); }
            load() { this.width = 640; this.height = 480; this.onload(); }
        },
        fetch: (url) => (url === '/api/roi/config'
            ? new Promise((resolve) => { answerConfig = () => resolve({ ok: true, json: async () => SAVED }); })
            : Promise.resolve({ ok: true, json: async () => ({ success: false }) })),
    });
    vm.runInContext(source, context);
    assert.strictEqual(images.length, 1, 'one load at start');

    if (configFirst) {
        answerConfig();
        await settle();
        images[0].load();
    } else {
        images[0].load();
        answerConfig();
        await settle();
    }
    assert.strictEqual(images.length, 2, 'the saved view loads the corrected image');
    images[1].load();
    await settle();

    assert.deepStrictEqual(problems, []);
    assert.strictEqual(vm.runInContext('savedRotation', context), 0, 'the saved view stays open');
    assert.strictEqual(elements['step-rotation'].style.display, 'none', 'step 1 is not opened');
    assert.ok(vm.runInContext('image', context) === images[1], 'the image requested last is shown');
}

(async () => {
    await openPage(true);
    await openPage(false);
    console.log('roi image loads: all checks passed');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
