'use strict';
// Behavior check for watermeter/static/find-regions.js together with roi-config.js, with the ids of the real template.

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.join(__dirname, '../../../watermeter');
const IDS = new Set();
const template = fs.readFileSync(path.join(ROOT, 'templates/roi_config.html'), 'utf8');
for (const [, id] of template.matchAll(/\bid="([^"]+)"/g)) {
    if (id.includes('{{ kind }}')) ['digits', 'analogs', 'markers'].forEach((kind) => IDS.add(id.replace('{{ kind }}', kind)));
    else IDS.add(id);
}
['camera', 'find', 'rotation', 'markers', 'digits', 'analogs', 'mqtt'].forEach((step) =>
    ['title', 'change', 'note'].forEach((part) => IDS.add(`${step}-${part}`)));

class Element {
    constructor(tag) {
        Object.assign(this, { tag, id: '', className: '', style: {}, dataset: {}, attributes: {}, nodes: [], listeners: {},
            hidden: false, disabled: false, checked: false, value: '', defaultValue: '', parent: null, width: 0, height: 0 });
        this.classList = { add() {}, remove() {}, toggle() {} };
    }
    get children() { return this.nodes.filter((node) => node instanceof Element); }
    append(...nodes) { nodes.forEach((node) => { if (node instanceof Element) node.parent = this; this.nodes.push(node); }); }
    replaceChildren(...nodes) { this.nodes = []; this.append(...nodes); }
    remove() {}
    set textContent(text) { this.nodes = text === '' ? [] : [String(text)]; }
    get textContent() { return this.nodes.map((node) => (typeof node === 'string' ? node : node.textContent)).join(''); }
    set innerHTML(_) { this.nodes = []; }
    setAttribute(name, value) { this.attributes[name] = value; }
    getAttribute(name) { return this.attributes[name] ?? null; }
    removeAttribute(name) { delete this.attributes[name]; }
    querySelector(selector) { return selector === 'span' ? (this.span = this.span || new Element('span')) : null; }
    querySelectorAll(tag) { return this.children.flatMap((node) => [...(node.tag === tag ? [node] : []), ...node.querySelectorAll(tag)]); }
    closest(tag) { return this.tag === tag ? this : this.parent ? this.parent.closest(tag) : null; }
    addEventListener(type, listener) { (this.listeners[type] = this.listeners[type] || []).push(listener); }
    fire(type, event = {}) { (this.listeners[type] || []).forEach((listener) => listener({ target: this, button: 0, isPrimary: true, ...event })); }
    focus() { Element.focused = this; }
    scrollIntoView() {}
    setPointerCapture() {}
    getBoundingClientRect() { return { left: 0, top: 0, width: this.width, height: this.height }; }
    toDataURL() { return 'data:,'; }
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 15));
const box = (x, y = 0.2) => ({ x, y, width: 0.05, height: 0.1 });
const AROUND = [box(0.8, 0.5), box(0.6, 0.7), box(0.4, 0.8), box(0.2, 0.6)];  // clockwise
const kind = (found, extra = {}) => ({ found, saved: [], keep: false, text: 'text', first: 0, last: found.length - 1, ...extra });
const VIEW = { rotation: 18, fisheye_correction: -0.15, tilt_x: 0, tilt_y: 0 };
const answer = (regions = {}, extra = {}) => ({ success: true, mark: 'm1', view: VIEW, direction_sure: true, message: 'Found.', ...extra,
    regions: { digits: kind([0.1, 0.2, 0.3, 0.4, 0.5].map((x) => box(x))), analogs: kind(AROUND),
        markers: kind([box(0.1, 0.9), box(0.9, 0.1)]), ...regions } });
const REGIONS = { markers: [box(0.1, 0.5), box(0.5, 0.5)], digits: { count: 3, rois: [0.3, 0.4, 0.5].map((x) => box(x)) },
    analogs: { count: 4, rois: AROUND } };
const REFERENCE = { taken_at: '2026-01-01T00:00:00+00:00', age_seconds: 60, age: '1 min' };
const EMPTY = { rotation: null, markers: [], digits: null, analogs: null, reference_image: REFERENCE };
const FULL = { rotation: 18, fisheye_correction: -0.15, ...REGIONS, reference_image: REFERENCE };

/** The page with the step open. `answers` by address: a value, a promise, or a function of the body. */
async function open({ saved = EMPTY, answers = {}, setup = false } = {}) {
    const elements = {};
    const requests = [];
    const texts = [];
    const page = { saved, answers, requests, texts, questions: [], alive: true };
    const byId = (id) => {
        assert.ok(IDS.has(id) || /^(marker|digit|analog)-\d/.test(id) || id === 'setup-complete', `no element #${id} in the template`);
        return (elements[id] = elements[id] || Object.assign(new Element('div'), { id }));
    };
    const drawn = new Proxy({ measureText: () => ({ width: 10 }), fillText: (text) => texts.push(text), clearRect: () => { texts.length = 0; } },
        { get: (target, name) => target[name] || (() => {}), set: () => true });
    const canvas = byId('roi-canvas');
    canvas.getContext = () => drawn;
    byId('roi-page').dataset.setup = String(setup);
    byId('arrows-mode-select').value = 'calibrated';
    const context = vm.createContext({
        console: { log() {}, error: (...words) => assert.fail(words.join(' ')) },
        setTimeout, clearTimeout,
        confirm: (text) => { page.questions.push(text); return true; },
        MqttConfig: { hasDraft: () => false, discard() {} },
        addEventListener() {},
        wmNumber: { read: () => 0 },
        wmTime: { format: (iso) => iso },
        wmCamera: { refresh: () => requests.push(['camera question', null]) },
        document: {
            getElementById: byId, addEventListener() {},
            createElement: (tag) => Object.assign(new Element(tag), { getContext: () => drawn }),
            querySelector: () => new Element('button'), querySelectorAll: () => [],
        },
        Image: class {
            constructor() { this.width = 1000; this.height = 1000; }
            set src(source) { this.source = source; setTimeout(() => this.onload()); }
        },
        fetch: async (url, options) => {
            const body = options && options.body ? JSON.parse(options.body) : null;
            requests.push([url, body]);
            const given = page.answers[url];
            let data = typeof given === 'function' ? given(body) : await given;
            if (!data && url === '/api/roi/config') data = page.saved;
            if (!data) data = { success: true, image: 'data:corrected', image_base64: 'AA', no_model: true, reference_image: REFERENCE };
            return { ok: true, status: data.status || 200, json: async () => data };
        },
    });
    context.window = context;
    for (const file of ['roi-config.js', 'find-regions.js']) {
        vm.runInContext(fs.readFileSync(path.join(ROOT, 'static', file), 'utf8'), context, { filename: file });
    }
    Object.assign(page, {
        byId,
        run: (code) => vm.runInContext(code, context),
        click: (id) => { assert.ok(!byId(id).disabled && !byId(id).hidden, `#${id} can be used`); byId(id).fire('click'); return settle(); },
        rows: (name) => byId(`find-${name}-list`).children,
        names: (name) => page.rows(name).map((row) => row.children[1].children[0].textContent).join(' '),
        row: async (name, i, text) => {
            const button = page.rows(name)[i].querySelectorAll('button').find((other) => other.textContent === text);
            assert.ok(button, `row ${i} has ${text}`);
            byId(`find-${name}-list`).fire('click', { target: button });
            await settle();
        },
        drag: (x1, y1, x2, y2) => {
            canvas.fire('pointerdown', { clientX: x1 * 1000, clientY: y1 * 1000 });
            canvas.fire('pointerup', { clientX: x2 * 1000, clientY: y2 * 1000 });
            canvas.fire('click', { clientX: x2 * 1000, clientY: y2 * 1000 });
        },
        sent: (url) => requests.filter(([address]) => address === url).map(([, body]) => body),
        text: (id) => byId(id).textContent,
    });
    await settle();
    page.run("setMqttState({ done: true, text: '' })");
    if (page.run('activeStep') !== 'find') page.run("openStep('find')");
    await settle();
    return page;
}

const SEARCH = '/api/roi/find-regions';
const SETUP = '/api/roi/setup';
const WRITES = [SETUP, '/api/roi/view', '/api/roi/markers', '/api/roi/digits', '/api/roi/analogs'];

async function found(regions, { extra, ...options } = {}) {
    const page = await open({ ...options, answers: { [SEARCH]: answer(regions, extra), ...options.answers } });
    await page.click('find-btn');
    return page;
}

async function firstSetup() {
    const page = await found({}, { setup: true });
    assert.ok(WRITES.every((url) => !page.sent(url).length), 'nothing is saved by the search');
    assert.strictEqual(page.text('find-summary'), 'Found.');
    assert.strictEqual(page.run('image.source'), 'data:corrected', 'the corrected image is shown');
    assert.strictEqual(page.names('digits'), 'D1 D2 D3 D4 D5');
    assert.strictEqual(page.names('analogs'), 'A1 A2 A3 A4');
    for (const name of ['D1', 'D5', 'A1', 'A4', 'M1', 'M2']) assert.ok(page.texts.includes(name), `${name} is in the image`);
    assert.deepStrictEqual(page.sent('/api/roi/digit-preview')[0].view, VIEW, 'values are read with the new correction');
    assert.ok(page.byId('find-digits-choice').hidden, 'there is nothing to keep');
    assert.strictEqual(page.text('find-save-btn'), 'Save all');
    page.saved = FULL;
    await page.click('find-save-btn');
    const [body] = page.sent(SETUP);
    assert.deepStrictEqual(body.view, VIEW);
    assert.deepStrictEqual([body.mark, body.digits.length, body.analogs, body.markers.length], ['m1', 5, AROUND, 2]);
    assert.strictEqual(page.run('activeStep'), null);
    assert.strictEqual(page.run('savedRotation'), 18);
    assert.strictEqual(page.byId('setup-complete').hidden, false, 'every step is finished');
}

async function namesOfDigits() {
    const page = await found();
    await page.row('digits', 2, 'Start here');
    assert.strictEqual(page.names('digits'), 'Not read Not read D1 D2 D3');
    assert.match(page.text('find-news'), /^D1 is now the third digit. 3 digits/);
    assert.ok(page.texts.includes('–'));
    await page.row('digits', 3, 'End here');
    assert.strictEqual(page.names('digits'), 'Not read Not read D1 D2 Not read');
    await page.row('digits', 0, 'Start here');
    await page.row('digits', 1, 'Remove');
    assert.strictEqual(page.names('digits'), 'D1 D2 D3 Not read');
    await page.click('find-save-btn');
    assert.deepStrictEqual(page.sent(SETUP)[0].digits.map((b) => b.x), [0.1, 0.3, 0.4]);
}

async function moreThanSixWheels() {
    const wheels = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => box(i / 10));
    const page = await found({ digits: kind(wheels, { first: 2, last: 7 }) });
    assert.strictEqual(page.names('digits'), 'Not read Not read D1 D2 D3 D4 D5 D6');
    await page.row('digits', 0, 'Start here');
    assert.strictEqual(page.names('digits'), 'D1 D2 D3 D4 D5 D6 Not read Not read');
    await page.row('digits', 7, 'End here');
    assert.strictEqual(page.names('digits'), 'Not read Not read D1 D2 D3 D4 D5 D6');
}

async function addAndDrawDigits() {
    const page = await found({ digits: kind([0.2, 0.3, 0.4].map((x) => box(x))) });
    await page.click('find-add-right-btn');
    await page.click('find-add-left-btn');
    assert.strictEqual(page.names('digits'), 'D1 D2 D3 D4 D5');
    await page.click('find-add-left-btn');
    assert.match(page.text('find-news'), /^Added|no room/);
    await page.click('find-draw-digits-btn');
    assert.strictEqual(page.byId('find-draw-digits-btn').attributes['aria-pressed'], 'true');
    page.drag(0.7, 0.2, 0.75, 0.3);
    await settle();
    assert.strictEqual(page.byId('find-draw-digits-btn').attributes['aria-pressed'], 'false');
    await page.click('find-save-btn');
    const xs = page.sent(SETUP)[0].digits.map((b) => b.x);
    assert.deepStrictEqual(xs, [...xs].sort());
    assert.ok(xs.includes(0.5) && xs.includes(0.7) && xs.length <= 6, xs.join());

    await page.run("openStep('find')");
    const single = await found({ digits: kind([]) });
    await single.click('find-draw-digits-btn');
    single.drag(0.1, 0.2, 0.15, 0.3);
    assert.strictEqual(single.names('digits'), 'D1');
    await single.click('find-draw-digits-btn');
    await single.click('find-draw-digits-btn');
    assert.strictEqual(single.run('overlays.mode'), null, 'the second click stops drawing');
}

async function namesOfDials() {
    const page = await found();
    await page.row('analogs', 1, 'This is A1');
    await page.click('find-save-btn');
    assert.deepStrictEqual(page.sent(SETUP)[0].analogs, [AROUND[1], AROUND[2], AROUND[3], AROUND[0]]);

    const own = await found();
    await own.click('find-number-btn');
    assert.ok(own.byId('find-save-btn').disabled, 'not while a dial has no name');
    await own.row('analogs', 2, 'This is A1');
    assert.match(own.text('find-news'), /Now select A2/);
    assert.ok(own.texts.includes('?') && !own.texts.includes('–'), 'only dials wait for a name');
    own.byId('roi-canvas').fire('click', { clientX: 820, clientY: 550 });  // the first one, in the image
    assert.strictEqual(own.names('analogs'), 'A2 ? A1 ?');
    await own.row('analogs', 3, 'This is A3');
    assert.strictEqual(own.names('analogs'), 'A1 A2 A3 A4', 'the last one follows by itself');
    await own.click('find-save-btn');
    assert.deepStrictEqual(own.sent(SETUP)[0].analogs, [AROUND[2], AROUND[0], AROUND[3], AROUND[1]]);

    const stopped = await found();
    await stopped.click('find-number-btn');
    await stopped.row('analogs', 2, 'This is A1');
    await stopped.click('find-number-btn');
    await stopped.click('find-save-btn');
    assert.deepStrictEqual(stopped.sent(SETUP)[0].analogs, AROUND, 'nothing was renamed');
}

async function drawADial() {
    const page = await found({ analogs: kind([AROUND[0], AROUND[1], AROUND[3]]) });
    await page.click('find-draw-analogs-btn');
    page.drag(0.4, 0.8, 0.45, 0.9);
    assert.match(page.text('find-news'), /Added as A3/);
    await page.click('find-save-btn');
    assert.deepStrictEqual(page.sent(SETUP)[0].analogs, AROUND);
}

async function partialResult() {
    const page = await found({ digits: kind([]), markers: kind([]) });
    assert.strictEqual(page.text('find-save-btn'), 'Save these');
    page.saved = { ...EMPTY, rotation: 18, analogs: REGIONS.analogs };
    await page.click('find-save-btn');
    const [body] = page.sent(SETUP);
    assert.deepStrictEqual([body.digits, body.markers], [null, null]);
    assert.strictEqual(page.run('activeStep'), 'markers', 'the first step that is still open');

    const one = await found({ markers: kind([]) });
    await one.click('find-draw-m1-btn');
    one.drag(0.1, 0.1, 0.2, 0.2);
    assert.strictEqual(one.text('find-save-btn'), 'Save these', 'one marker is not enough');
    await one.click('find-draw-m2-btn');
    one.drag(0.8, 0.8, 0.9, 0.9);
    assert.strictEqual(one.text('find-save-btn'), 'Save all');
    await one.click('find-save-btn');
    assert.deepStrictEqual(one.sent(SETUP)[0].markers.map((b) => b.x), [0.1, 0.8]);
}

async function onlyDigitsWithoutACorrection() {
    const page = await found({ analogs: kind([]), markers: kind([]) }, { extra: { view: null }, saved: { ...EMPTY, rotation: 5 } });
    assert.ok(page.byId('find-turn-180-btn').hidden);
    assert.ok(!page.sent('/api/roi/correction-preview').length, 'the image stays');
    await page.click('find-save-btn');
    assert.strictEqual(page.sent(SETUP)[0].view, null, 'so does the correction');
    assert.ok(!('view' in page.sent('/api/roi/digit-preview')[0]));
}

const mine = (keep) => ({ digits: kind([0.1, 0.2, 0.3, 0.4, 0.5].map((x) => box(x)), { saved: REGIONS.digits.rois, keep, first: 2, last: 4 }),
    analogs: kind(AROUND, { saved: AROUND, keep }), markers: kind([box(0.1, 0.9), box(0.9, 0.1)], { saved: REGIONS.markers, keep }) });

async function savedRegionsThatFit() {
    const page = await found(mine(true), { saved: FULL });
    assert.ok(page.byId('find-digits-mine').checked && !page.byId('find-digits-choice').hidden);
    assert.ok(page.byId('find-save-btn').disabled, 'nothing would change');
    assert.match(page.text('find-why'), /nothing to save/);
    assert.ok(page.texts.includes('D3') && !page.texts.includes('D5'), 'mine are shown');
    page.byId('find-analogs-found').fire('change');
    assert.strictEqual(page.byId('find-calibrate').hidden, false);
    await page.click('find-save-btn');
    const [body] = page.sent(SETUP);
    assert.deepStrictEqual([body.digits, body.markers, body.analogs], [null, null, AROUND]);

    const turned = await found(mine(true), { saved: { ...FULL, rotation: 12 } });
    await turned.click('find-save-btn');
    assert.deepStrictEqual(turned.sent(SETUP)[0], { mark: 'm1', view: VIEW, digits: null, analogs: null, markers: null });
}

async function savedRegionsThatDoNotFit() {
    const page = await found(mine(false), { saved: FULL });
    assert.strictEqual(page.names('digits'), 'Not read Not read D1 D2 D3');
    await page.row('digits', 1, 'Start here');
    await page.click('find-save-btn');
    assert.strictEqual(page.sent(SETUP)[0].digits.length, 4);
    assert.match(page.text('roi-hint'), /number of digits changed/);
}

async function fewerDialsThanSaved() {
    const text = '3 dials found, 4 are saved. Your boxes stay as they are.';
    const page = await found({ ...mine(false), analogs: kind(AROUND.slice(1), { saved: AROUND, keep: true, text }) }, { saved: FULL });
    assert.strictEqual(page.text('find-analogs-text'), text);
    await page.click('find-save-btn');
    assert.strictEqual(page.sent(SETUP)[0].analogs, null);
}

async function onlyWhatWasShownIsSaved() {
    const page = await found();
    page.run(`(() => { const show = document.getElementById('find-markers-list'); show.replaceChildren = () => { throw new Error('odd'); }; })()`);
    assert.throws(() => page.byId('find-digits-found').fire('change'), /odd/);  // a list that cannot be shown
    const fresh = await open({ answers: { [SEARCH]: answer() } });
    fresh.byId('find-markers-list').replaceChildren = () => { throw new Error('odd'); };
    fresh.byId('find-btn').fire('click');
    process.once('unhandledRejection', () => {});
    await settle();
    fresh.byId('find-save-btn').fire('click');
    await settle();
    const [body] = fresh.sent(SETUP);
    assert.ok(body.digits && body.analogs);
    assert.strictEqual(body.markers, null, 'they never were in the list');
}

async function turning() {
    const page = await found({}, { extra: { direction_sure: false } });
    assert.strictEqual(page.byId('find-turn-36-btn').hidden, false);
    page.answers[SEARCH] = answer({}, { direction_sure: null, mark: 'm2', view: { ...VIEW, rotation: -162 } });
    await page.click('find-turn-180-btn');
    assert.deepStrictEqual(page.sent(SEARCH)[1].view, { ...VIEW, rotation: -162 });
    assert.strictEqual(page.byId('find-turn-36-btn').hidden, false, 'it may be needed again');
    page.answers[SEARCH] = { success: false, message: 'No digits and no dials were found.' };
    await page.click('find-turn-36-btn');
    assert.match(page.text('find-save-message'), /No digits/);
    await page.click('find-save-btn');
    assert.strictEqual(page.sent(SETUP)[0].mark, 'm2', 'the result before stays');
}

async function refusals() {
    const page = await open({ answers: { [SEARCH]: { success: false, message: 'No digits and no dials were found. Why.' } } });
    await page.click('find-btn');
    assert.strictEqual(page.text('find-message'), 'No digits and no dials were found. Why.');
    assert.strictEqual(page.byId('find-review').hidden, true);
    assert.strictEqual(page.byId('find-btn').disabled, false);

    const faulty = await found({}, { answers: { [SETUP]: { success: false, message: 'Not saved. The disk is full' } } });
    await faulty.click('find-save-btn');
    assert.strictEqual(faulty.text('find-save-message'), 'Not saved. The disk is full');
    assert.strictEqual(faulty.byId('find-save-btn').disabled, false, 'it can be tried again');
    assert.strictEqual(faulty.run('savedRotation'), null);
    faulty.answers[SETUP] = { success: false, message: 'The image changed. Search again.', status: 409 };
    await faulty.click('find-save-btn');
    assert.strictEqual(faulty.text('find-message'), 'The image changed. Search again.');
    assert.strictEqual(faulty.byId('find-review').hidden, true);
}

async function cancelling() {
    const page = await found({}, { saved: FULL });
    await page.click('find-cancel-btn');
    assert.match(page.run('image.source'), /corrected-reference-image/, 'the saved correction is shown again');
    assert.ok(page.texts.includes('D3') && !page.texts.includes('D5'), 'and the saved regions');
    await page.click('find-btn');
    page.run("openStep('digits')");
    assert.match(page.questions[0], /Discard the unsaved changes of .Find regions/);
    assert.strictEqual(page.run('overlays.digits.length'), 3);
    assert.ok(WRITES.every((url) => !page.sent(url).length));
}

async function lateAnswers() {
    for (const [why, action] of [['closed', "cancelStep('find')"], ['new image', 'fetchAndReload()']]) {
        let give;
        const page = await open({ saved: FULL, answers: { [SEARCH]: new Promise((resolve) => { give = resolve; }) } });
        page.byId('find-btn').fire('click');
        await settle();
        assert.ok(page.byId('find-btn').disabled);
        await page.run(action);
        give(answer());
        await settle();
        assert.strictEqual(page.run('wmFind.reviewing'), false, why);
        assert.strictEqual(page.byId('find-btn').disabled, false, why);
        assert.ok(!page.sent('/api/roi/correction-preview').length, why);
    }
}

async function reloadInTheStep() {
    const requests = {};
    for (const button of ['reload-btn', 'find-reload-btn']) {
        const page = await open({ saved: FULL });
        assert.strictEqual(page.byId('find-moved').hidden, false);
        page.requests.length = 0;
        await page.click(button);
        requests[button] = page.requests;
        assert.strictEqual(page.text('find-age'), '1 min');
    }
    assert.ok(requests['reload-btn'].some(([url]) => url === 'camera question'));
    assert.deepStrictEqual(requests['find-reload-btn'], requests['reload-btn'], 'both do the same');
    const page = await found({}, { saved: FULL });
    await page.click('reload-btn');
    assert.match(page.text('find-message'), /reloaded. Search again/, 'the result was for the earlier image');
    assert.ok((await open()).byId('find-moved').hidden, 'not without saved regions');
}

async function byHand() {
    const page = await open({ setup: true });
    await page.click('find-hand-btn');
    assert.strictEqual(page.run('activeStep'), 'rotation');
    assert.ok((await open({ saved: FULL })).byId('find-hand-btn').hidden, 'nothing is left to do by hand');
    const done = await open({ saved: FULL });
    done.run("cancelStep('find')");
    assert.strictEqual(done.byId('step-find').dataset.state, 'open');
    assert.strictEqual(done.text('find-change'), 'Start');
}

(async () => {
    for (const check of [firstSetup, namesOfDigits, moreThanSixWheels, addAndDrawDigits, namesOfDials, drawADial, partialResult,
        onlyDigitsWithoutACorrection, savedRegionsThatFit, savedRegionsThatDoNotFit, fewerDialsThanSaved, onlyWhatWasShownIsSaved,
        turning, refusals, cancelling, lateAnswers, reloadInTheStep, byHand]) {
        try {
            await check();
        } catch (error) {
            error.message = `${check.name}: ${error.message}`;
            throw error;
        }
    }
    console.log('find regions: all checks passed');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
