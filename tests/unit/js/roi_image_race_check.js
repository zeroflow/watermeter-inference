'use strict';
// Behavior check for watermeter/static/roi-config.js: overlapping image loads, and which step is open.
// Usage: node roi_image_race_check.js <path to roi-config.js>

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
    reference_image: { taken_at: '2026-01-01T00:00:00+00:00', age_seconds: 60, age: '1 min' },
};
const EMPTY = { fisheye_correction: null, rotation: null, markers: [], digits: { count: 3, rois: [] },
    analogs: { count: 4, rois: [] }, reference_image: null };
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

function makePage({ setup = false, saved = SAVED, confirmAnswer = true } = {}) {
    const images = [];
    const elements = {};
    const problems = [];
    const questions = [];
    const requests = [];
    const ctx = new Proxy({
        ellipse(x, y, radiusX, radiusY) {
            if (radiusX < 0 || radiusY < 0) throw new Error('negative ellipse radius');
        },
        measureText: () => ({ width: 10 }),
    }, { get: (target, name) => target[name] || (() => {}), set: () => true });
    const makeElement = () => ({
        value: '', defaultValue: '', innerHTML: '', textContent: '', hidden: false, style: {}, dataset: {},
        classList: { add() {}, remove() {}, toggle() {} },
        addEventListener() {}, querySelector: () => makeElement(), querySelectorAll: () => [],
        append() {}, replaceChildren() {}, setAttribute() {}, removeAttribute() {}, focus() {}, scrollIntoView() {},
        getAttribute: () => null, getContext: () => ctx, toDataURL: () => 'data:,',
    });
    const element = (id) => (elements[id] = elements[id] || makeElement());
    element('roi-page').dataset.setup = String(setup);
    let answerConfig;
    const context = vm.createContext({
        console: { log() {}, error: (...args) => problems.push(args.join(' ')) },
        setTimeout, clearTimeout,
        alert: (text) => problems.push(text),
        confirm: (text) => { questions.push(text); return confirmAnswer; },
        MqttConfig: { hasDraft: () => false, discard() {} },
        window: {
            addEventListener() {},
            wmNumber: { read: (input) => (input.value === '' ? null : Number(input.value)) },
            wmTime: { format: (iso) => iso },
        },
        document: {
            getElementById: element, createElement: makeElement, addEventListener() {},
            querySelector: (selector) => (selector.includes('aria-invalid') ? null : makeElement()),
            querySelectorAll: () => [],
        },
        Image: class {
            constructor() { this.width = 0; this.height = 0; images.push(this); }
            load() { this.width = 640; this.height = 480; this.onload(); }
        },
        fetch: (url, options) => {
            requests.push([url, options && options.body ? JSON.parse(options.body) : null]);
            if (url === '/api/roi/config') {
                return new Promise((resolve) => { answerConfig = () => resolve({ ok: true, json: async () => saved }); });
            }
            const preview = url.endsWith('-preview');
            return Promise.resolve({ ok: true, json: async () => ({ success: !preview, message: 'no', url: 'http://camera/a.jpg',
                reference_image: SAVED.reference_image }) });
        },
    });
    vm.runInContext(source, context);
    const run = (code) => vm.runInContext(code, context);
    const state = (id) => elements[id].dataset.state;
    return { images, elements, problems, questions, requests, run, state, answer: () => answerConfig() };
}

async function overlappingLoads(newestFirst) {
    const page = makePage();
    assert.strictEqual(page.images.length, 1, 'one load at start');
    page.answer();
    await settle();
    page.run('fetchAndReload()');
    await settle();
    assert.strictEqual(page.images.length, 2, 'Reload image loads the new one');
    (newestFirst ? [1, 0] : [0, 1]).forEach((i) => page.images[i].load());
    await settle();

    assert.deepStrictEqual(page.problems, []);
    assert.strictEqual(page.run('savedRotation'), 0, 'the saved view stays open');
    assert.strictEqual(page.elements['rotation-edit'].hidden, true, 'step 1 is not opened');
    assert.strictEqual(page.run('activeStep'), null, 'a finished setup opens no step');
    assert.ok(page.run('image') === page.images[1], 'the image requested last is shown');
}

async function configAfterImage() {
    const page = makePage();
    page.images[0].load();
    page.answer();
    await settle();
    assert.deepStrictEqual(page.problems, []);
    assert.strictEqual(page.run('activeStep'), null);
}

async function firstSetup() {
    const page = makePage({ setup: true, saved: EMPTY });
    page.answer();
    await settle();
    page.run("setMqttState({ done: false, text: '' })");
    assert.strictEqual(page.run('activeStep'), 'camera');
    ['step-rotation', 'step-markers', 'step-digits', 'step-analogs'].forEach((id) =>
        assert.strictEqual(page.state(id), 'locked', id));
    assert.strictEqual(page.elements['markers-edit'].hidden, true, 'a locked step shows no controls');
    assert.match(page.elements['markers-note'].textContent, /Finish .Camera. first/);

    page.elements['image-source-url'].value = 'http://camera/a.jpg';
    await page.run('testImageSource()');
    page.images[1].load();
    assert.strictEqual(page.run('activeStep'), 'rotation');
    await page.run('saveRotation()');
    page.images[page.images.length - 1].load();
    assert.strictEqual(page.run('activeStep'), 'markers');
    await page.run('saveMarkers()');
    assert.strictEqual(page.run('activeStep'), 'markers', 'nothing is saved before both markers are drawn');
    for (const [step, save] of [['markers', 'saveMarkers()'], ['digits', 'saveDigits()'], ['analogs', 'saveAnalogs()']]) {
        assert.strictEqual(page.run('activeStep'), step);
        page.run(`overlays.${step} = overlays.${step}.map(() => fromSaved({ x: 0.1, y: 0.1, width: 0.2, height: 0.2 }))`);
        await page.run(save);
    }
    assert.strictEqual(page.run('activeStep'), 'mqtt');
    page.run("document.getElementById('setup-complete').hidden = true");
    page.run("setMqttState({ done: true, text: '' }); stepSaved('mqtt')");
    assert.strictEqual(page.elements['setup-complete'].hidden, false);
    assert.deepStrictEqual(page.problems, []);
}

async function singleStep() {
    const page = makePage();
    page.images[0].load();
    page.answer();
    await settle();
    page.run("openStep('markers')");
    page.requests.length = 0;
    await page.run('saveMarkers()');
    assert.strictEqual(page.run('activeStep'), null, 'the other steps stay finished');
    assert.deepStrictEqual(page.requests.map(([url]) => url), ['/api/roi/markers'], 'only this step is written');

    // An unchanged correction changes nothing, a changed one asks to check the regions
    page.run("openStep('rotation')");
    await page.run('saveRotation()');
    assert.strictEqual(page.run('activeStep'), null);
    page.run("openStep('rotation'); rotationFine.value = 1.5");
    await page.run('saveRotation()');
    assert.strictEqual(page.run('activeStep'), 'markers');
    assert.strictEqual(page.run('saved.digits.length'), 1, 'the regions are kept');
    assert.strictEqual(page.state('step-digits'), 'locked');
    await page.run('saveMarkers()');
    await page.run('saveDigits()');
    await page.run('saveAnalogs()');
    assert.strictEqual(page.run('activeStep'), null);
}

async function draftIsNotLost() {
    const page = makePage({ confirmAnswer: false });
    page.images[0].load();
    page.answer();
    await settle();
    page.run("openStep('digits')");
    page.run('overlays.digits[0].x = 0.5');
    page.run("openStep('markers')");
    assert.strictEqual(page.questions.length, 1, 'leaving a changed step asks first');
    assert.strictEqual(page.run('activeStep'), 'digits');
    page.run("cancelStep('digits')");
    assert.strictEqual(page.run('overlays.digits[0].x'), 0.1, 'Cancel brings the saved region back');
}

/** The server cuts at int(share * size): every pixel can be reached and survives four decimals. */
async function everyPixelCanBeReached() {
    const page = makePage();
    for (const size of [640, 1200, 1333, 1600, 3000]) {
        for (let pixel = 0; pixel <= size; pixel++) {
            const share = page.run(`pixelToShare(${pixel}, ${size})`);
            assert.strictEqual(Math.floor(Number(share.toFixed(4)) * size), pixel, `pixel ${pixel} of ${size}`);
        }
    }
}

async function buttonsMoveByPixels() {
    const page = makePage();
    page.images[0].load();
    page.answer();
    await settle();
    page.run("openStep('digits')");
    page.run("image.width = 1600; image.height = 1200; render(); updateDigitInputs(0)");
    const pixels = (key, size) => page.run(`Math.floor(overlays.digits[0].${key} * ${size})`);
    page.requests.length = 0;
    const left = pixels('x', 1600);
    for (let i = 0; i < 5; i++) page.run("moveRegion('digit', 0, 'x', 1)");
    assert.strictEqual(pixels('x', 1600), left + 5, 'each step is one pixel');
    page.run("moveRegion('digit', 0, 'x', -5)");
    assert.strictEqual(pixels('x', 1600), left, 'and back to where it was');
    assert.deepStrictEqual(page.requests, [], 'nothing is read while it moves');
    await new Promise((resolve) => setTimeout(resolve, 350));
    assert.strictEqual(page.requests.length, 1, 'it is read once when it rests');

    page.run("moveRegion('digit', 0, 'x', -9999)");
    assert.strictEqual(pixels('x', 1600), 0);
    page.run("moveRegion('digit', 0, 'y', 9999)");
    assert.strictEqual(pixels('y', 1200) + pixels('height', 1200), 1200, 'the box stays within the image');
    page.run("moveRegion('digit', 0, 'w', -9999)");
    assert.ok(page.run('overlays.digits[0].width') >= 0.01, 'the box keeps the smallest size that can be saved');
    await new Promise((resolve) => setTimeout(resolve, 350));

    page.run("document.getElementById('digit-1-x').value = '0.6134'; updateDigitFromInput(0)");
    assert.strictEqual(page.run('overlays.digits[0].x'), 0.6134, 'a typed value keeps four decimals');
    assert.deepStrictEqual(page.problems, []);
}

(async () => {
    await overlappingLoads(true);
    await overlappingLoads(false);
    await configAfterImage();
    await firstSetup();
    await singleStep();
    await draftIsNotLost();
    await everyPixelCanBeReached();
    await buttonsMoveByPixels();
    console.log('roi image loads: all checks passed');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
