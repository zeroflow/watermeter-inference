'use strict';
// Behavior check for watermeter/static/roi-config.js: overlapping image loads, which step is open, and the suggestion.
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

// `answers`: what the server says by address, in place of the usual answer. Can be a promise.
function makePage({ setup = false, saved = SAVED, confirmAnswer = true, answers = {} } = {}) {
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
            if (answers[url]) return Promise.resolve(answers[url]).then((data) => ({ ok: true, json: async () => data }));
            if (url === '/api/roi/config' && answerConfig) return Promise.resolve({ ok: true, json: async () => saved });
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
    assert.strictEqual(page.run('activeStep'), 'find', 'the search comes first');
    page.run('setUpByHand()');
    assert.strictEqual(page.run('activeStep'), 'rotation', 'and can be left out');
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
    const saved = { ...SAVED };
    const answers = { '/api/roi/view': { success: true, regions: 'unchanged' } };
    const page = makePage({ saved, answers });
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
    answers['/api/roi/view'] = { success: true, regions: 'check' };
    saved.regions_to_check = ['markers', 'digits', 'analogs'];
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

const FOUND = { success: true, rotation: -162.3, fisheye_correction: -0.15, tilt_x: 2.5, tilt_y: -4, direction_sure: true,
    message: 'Calculated from 4 dials.' };

/** The page with the step for the correction open. */
async function correctionPage(answers, saved = SAVED) {
    const page = makePage({ answers, saved });
    page.images[0].load();
    page.answer();
    await settle();
    page.run("openStep('rotation')");
    page.requests.length = 0;
    page.sliders = () => page.run('sliderValues()');
    page.urls = () => page.requests.map(([url]) => url);
    return page;
}

async function suggestionIsShownAndNotSaved() {
    const page = await correctionPage({ '/api/roi/suggest-view': FOUND });
    await page.run('suggestCorrection()');
    assert.strictEqual(page.sliders(), '-162,-0.3,-0.15,2.5,-4');
    assert.deepStrictEqual(page.urls(), ['/api/roi/suggest-view', '/api/roi/correction-preview'], 'nothing is saved');
    assert.deepStrictEqual(page.requests[1][1], { fisheye_correction: -0.15, rotation: -162.3, tilt_x: 2.5, tilt_y: -4 });
    assert.strictEqual(page.elements['suggest-message'].textContent, FOUND.message);
    assert.strictEqual(page.elements['tilt-details'].open, true);
    assert.strictEqual(page.elements['turn-36-btn'].hidden, true);
    assert.strictEqual(page.elements['suggest-btn'].disabled, false);

    page.run('turnBy(180)');
    assert.strictEqual(page.sliders(), '17,0.7,-0.15,2.5,-4', 'lens and tilt stay');
    page.run("cancelStep('rotation'); openStep('rotation')");
    assert.strictEqual(page.sliders(), '0,0,0,0,0', 'Cancel brings the saved values back');
    assert.strictEqual(page.elements['suggest-message'].textContent, '');
    assert.ok(!page.urls().includes('/api/roi/view'));
}

async function unsureDirection() {
    const page = await correctionPage({ '/api/roi/suggest-view': { ...FOUND, rotation: 160, direction_sure: false } });
    await page.run('suggestCorrection()');
    assert.strictEqual(page.elements['turn-36-btn'].hidden, false);
    page.run('turnBy(36)');
    assert.strictEqual(page.run('getTotalRotation()'), -164);
    assert.strictEqual(page.elements['turn-36-btn'].hidden, false, 'it may be needed again');
}

async function refusalKeepsTheSliders() {
    const page = await correctionPage({ '/api/roi/suggest-view': { success: false, message: 'No suggestion. Why.' } });
    page.run('rotationFine.value = 1.5');
    await page.run('suggestCorrection()');
    assert.strictEqual(page.sliders(), '0,1.5,0,0,0');
    assert.strictEqual(page.elements['suggest-message'].textContent, 'No suggestion. Why.');
    assert.match(page.elements['suggest-message'].className, /fault/);
    assert.deepStrictEqual(page.urls(), ['/api/roi/suggest-view']);
}

async function lateSuggestionIsDropped() {
    const actions = { 'the step was closed': "cancelStep('rotation')", 'a slider was moved': 'rotationFine.value = 1; sliderMoved()',
        'there is a new image': 'fetchAndReload()', 'set to zero': 'resetStep1()' };
    for (const [why, action] of Object.entries(actions)) {
        let answer;
        const page = await correctionPage({ '/api/roi/suggest-view': new Promise((resolve) => { answer = resolve; }),
            '/api/roi/fetch-image': { success: true, reference_image: SAVED.reference_image } });
        const running = page.run('suggestCorrection()');
        assert.strictEqual(page.elements['suggest-btn'].disabled, true);
        await page.run(action);
        await settle();
        const before = page.sliders();
        answer(FOUND);
        await running;
        assert.strictEqual(page.sliders(), before, why);
        assert.strictEqual(page.elements['suggest-message'].textContent, '', why);
        assert.strictEqual(page.elements['suggest-btn'].disabled, false, why);
    }
}

async function correctionIsSavedInOneStep() {
    const saved = { ...SAVED };
    const answers = { '/api/roi/suggest-view': FOUND, '/api/roi/view': { success: true, regions: 'moved' } };
    const page = await correctionPage(answers, saved);
    await page.run('suggestCorrection()');
    saved.digits = { count: 1, rois: [{ ...region, x: 0.55 }] };
    page.requests.length = 0;
    await page.run('saveRotation()');
    assert.deepStrictEqual(page.requests[0], ['/api/roi/view',
        { rotation: -162.3, fisheye_correction: -0.15, tilt_x: 2.5, tilt_y: -4 }]);
    assert.strictEqual(page.run('overlays.digits[0].x'), 0.55, 'the moved regions are shown');
    assert.strictEqual(page.run('activeStep'), null, 'no region waits for a check');
    assert.match(page.elements['roi-hint'].textContent, /moved along/);
    assert.match(page.elements['rotation-result'].textContent, /tilt 2.5/);

    page.run("openStep('rotation'); rotationFine.value = 1");
    answers['/api/roi/view'] = { success: false, message: 'Not saved. The disk is full' };
    await page.run('saveRotation()');
    assert.strictEqual(page.elements['rotation-message'].textContent, 'Not saved. The disk is full');
    assert.strictEqual(page.run('savedRotation'), -162.3);
    assert.strictEqual(page.run('activeStep'), 'rotation');
}

async function unusualSavedValuesStay() {
    const page = await correctionPage({}, { ...SAVED, rotation: 400, fisheye_correction: 1.5 });
    await page.run('saveRotation()');
    assert.ok(!page.urls().includes('/api/roi/view'), 'nothing was changed, so nothing is saved');
    assert.strictEqual(page.run('savedFisheye'), 1.5);
    assert.strictEqual(page.run('activeStep'), null);
}

async function regionsToCheckAfterAReload() {
    const page = makePage({ saved: { ...SAVED, regions_to_check: ['digits', 'analogs'] } });
    page.images[0].load();
    page.answer();
    await settle();
    page.run("setMqttState({ done: true, text: '' })");
    assert.strictEqual(page.run('activeStep'), 'digits', 'the first of them is open');
    assert.strictEqual(page.state('step-markers'), 'done');
    await page.run('saveDigits()');
    assert.strictEqual(page.run('activeStep'), 'analogs');
    page.run("cancelStep('analogs')");
    assert.strictEqual(page.elements['analogs-change'].textContent, 'Check');
    assert.strictEqual(page.elements['digits-change'].textContent, 'Change');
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
    await suggestionIsShownAndNotSaved();
    await unsureDirection();
    await refusalKeepsTheSliders();
    await lateSuggestionIsDropped();
    await correctionIsSavedInOneStep();
    await unusualSavedValuesStay();
    await regionsToCheckAfterAReload();
    await draftIsNotLost();
    await everyPixelCanBeReached();
    await buttonsMoveByPixels();
    console.log('roi image loads: all checks passed');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
