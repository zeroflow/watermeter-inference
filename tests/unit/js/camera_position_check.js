'use strict';
// Behavior check for camera-position.js, and for what calibration.js makes of outdated images and calibrations.

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const folder = path.join(__dirname, '../../../watermeter/static');
const settle = () => new Promise((resolve) => setTimeout(resolve, 10));

function makePage(files, respond) {
    const elements = {};
    const requests = [];
    const ready = [];
    let focused = null;
    const makeElement = (id = '') => {
        const classes = new Set();
        const listeners = {};
        const element = {
            id, textContent: '', hidden: false, disabled: false, dataset: {}, style: {}, children: [], classes,
            classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)), add: (name) => classes.add(name) },
            addEventListener: (name, action) => { listeners[name] = action; },
            click: () => listeners.click(),
            focus: () => { focused = id; },
            setAttribute() {}, querySelector: () => makeElement(),
            replaceChildren(...nodes) { this.children = nodes; },
        };
        return element;
    };
    const context = vm.createContext({
        setTimeout: () => 0, clearTimeout() {}, confirm: () => true, Date,
        fetch: async (url, options) => {
            const body = options && options.body ? JSON.parse(options.body) : null;
            requests.push([url, body]);
            const [status, data] = respond(url, body);
            return { ok: status < 400, status, json: async () => data };
        },
        document: {
            getElementById: (id) => (elements[id] = elements[id] || makeElement(id)),
            createElement: () => makeElement(), querySelector: () => ({ value: 'hours' }),
            addEventListener: (name, action) => { if (name === 'DOMContentLoaded') ready.push(action); },
        },
    });
    context.window = context;
    context.wmTime = { format: (iso) => iso };
    files.forEach((file) => vm.runInContext(fs.readFileSync(path.join(folder, file), 'utf8'), context, { filename: file }));
    ready.forEach((action) => action());
    return { element: context.document.getElementById, requests, context, focused: () => focused };
}

const QUESTION = { state: 'question', view: 'abc', title: 'Was the camera moved?', text: 'Shifted.' };
const MOVED = { state: 'moved', view: 'abc', title: 'The camera was moved.', text: 'Not used.' };
const OK = { state: 'ok', view: 'first', title: '', text: '' };

const session = (values) => ({ collecting: false, target: null, frames: 0, frames_on_disk: 895, min_frames: 20, frames_usable: true,
    elapsed_seconds: 60, job: { state: 'failed', message: null }, ...values });
const calibration = (values) => ({ created_at: 'then', dials: {}, report: {}, pivot_overrides: {}, outdated: '', ...values });
const status = (camera, sessionValues, calibrationValues) => ({ success: true, arrows_mode: 'calibrated', analog_ids: [],
    session: session(sessionValues), calibration: calibration(calibrationValues), readings: {}, no_needle: [], camera });

(async () => {
    // The question, its answer, and an answer that comes too late
    let answer = [200, { success: true, camera: MOVED }];
    const page = makePage(['camera-position.js'], (url) => (url.endsWith('/answer') ? answer : [200, { success: true, camera: QUESTION }]));
    let told = 0;
    page.context.wmCamera.onAnswer = () => { told += 1; };
    await page.context.wmCamera.refresh();
    const shown = (id) => !page.element(id).hidden;
    assert.deepStrictEqual([shown('camera-position'), shown('camera-answers'), shown('camera-link')], [true, true, false]);
    page.element('camera-yes').click();
    assert.ok(page.element('camera-no').disabled, 'no second answer while the first one is on its way');
    await settle();
    assert.deepStrictEqual(page.requests[1], ['/api/camera-position/answer', { moved: true, view: 'abc' }]);
    assert.deepStrictEqual([shown('camera-answers'), shown('camera-link'), page.focused(), told], [false, true, 'camera-title', 1]);
    assert.ok(!page.element('camera-no').disabled);
    answer = [409, { success: false, message: 'Not open any more', camera: QUESTION }];
    page.element('camera-no').click();
    await settle();
    assert.strictEqual(page.element('camera-failed').textContent, 'Not open any more.');
    assert.ok(shown('camera-answers'));
    page.context.wmCamera.show(OK);
    assert.ok(!shown('camera-position'));

    // The Calibration page
    const calibrationPage = async (...values) => {
        const result = makePage(['camera-position.js', 'calibration.js'], () => [200, status(...values)]);
        await settle();
        const main = ['run-btn', 'collect-start'].filter((id) => result.element(id).classes.has('primary'));
        return { main, run: !result.element('run-btn').disabled, text: result.element('run-text').textContent,
            title: result.element('cal-status-title').textContent, status: result.element('cal-status-text').textContent,
            collecting: result.element('collect-text').textContent };
    };
    const moved = await calibrationPage(MOVED, { frames_usable: false }, { outdated: 'moved' });
    assert.deepStrictEqual([moved.main, moved.run, moved.title], [['collect-start'], false, 'The calibration is not used']);
    assert.ok(moved.text.startsWith('895 images are from an earlier camera position and are not used.'));
    const shifted = await calibrationPage({ ...MOVED, state: 'shifted' }, {}, { outdated: 'shifted' });
    assert.deepStrictEqual([shifted.main, shifted.run, shifted.text], [['run-btn'], true, '895 images are ready.']);
    const asked = await calibrationPage(QUESTION, { frames_usable: false }, { outdated: 'question' });
    assert.deepStrictEqual([asked.main, asked.run, asked.text], [[], false, '895 images wait for your answer above.']);
    const paused = await calibrationPage(QUESTION, { frames_usable: false, collecting: true, target: { type: 'hours', value: 24 } });
    assert.ok(paused.collecting.endsWith('waiting for your answer above'));
    const fine = await calibrationPage(OK, { job: { state: 'done' } }, { report: { dropped_centres: ['analog_2'] } });
    assert.deepStrictEqual([fine.main, fine.title], [[], 'Calibrated']);
    assert.ok(fine.status.includes('The centre of A2 set by hand belonged to an earlier picture and was dropped.'));
    assert.ok(!fine.status.includes('dark image'));
    const darkPage = makePage(['camera-position.js', 'calibration.js'],
        () => [200, { ...status(OK), needle_cut_off: ['analog_1', 'analog_4'] }]);
    await settle();
    const note = darkPage.element('cal-status-text').textContent;
    assert.ok(note.includes('a part of the needle of A1, A4 is not recognised') && note.includes('Calibrate again'));
    assert.strictEqual(darkPage.element('cal-status-title').textContent, 'Calibrated', 'a note, no problem');
    console.log('camera position: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
