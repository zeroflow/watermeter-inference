'use strict';
// Behavior check for the Training page: bars, seeds, training state, result of a matrix, queue.

const assert = require('assert');
const { load } = require('./fake_dom');

const view = load([]);
const call = (name, ...args) => JSON.parse(JSON.stringify(view.run(`${name}(...${JSON.stringify(args)})`)));

// ----- Bars -----

const digits = call('digitBars', { 0: 100, 1: 50, 2: 49, NAN: 400 });
assert.strictEqual(digits.rows.length, 10);
assert.strictEqual(digits.rows[0].share, 1, 'NAN must not squeeze the digits');
assert.deepStrictEqual(digits.rows.slice(0, 4).map((row) => row.low), [false, false, true, true]);
assert.deepStrictEqual([digits.nan, digits.total], [{ count: 400, low: false }, 599]);
assert.strictEqual(call('digitBars', {}).rows[0].share, 0);

const dials = call('dialBars', { '3.0': 30, '3.9': 20, '7.5': 10 });
assert.deepStrictEqual([dials.rows[3].count, dials.rows[3].low, dials.rows[3].share], [50, false, 1]);
assert.deepStrictEqual([dials.rows[7].low, dials.rows[7].share, dials.total], [true, 0.2, 60]);
assert.strictEqual(dials.rows[3].tenths.length, 10, 'tenths without images are listed too');
assert.deepStrictEqual([dials.rows[3].tenths[9].name, dials.rows[3].tenths[9].count], ['3.9', 20]);
assert.ok(!('low' in dials.rows[3].tenths[0]));

// ----- Labels of the calibration -----

const stock = (values) => call('labellingStock', { limit: 2000, stock: { archived: 875, images: 0, outdated: 0, problem: null, calibrate: false, ...values } });
assert.deepStrictEqual(stock({}), {
    text: '875 images in the archive. No dial image is labelled by the calibration yet.', canStart: true, canDelete: false,
});
assert.ok(stock({ archived: 20000 }).text.startsWith('20000 images in the archive. A run uses 2000 of them, spread over the whole time.'));
assert.deepStrictEqual([stock({ archived: 0 }).canStart, stock({ archived: 0 }).text.includes('archive_raw_images: true')], [false, true]);
const moved = stock({ archived: 500, earlier: 3000 });
assert.deepStrictEqual([moved.canStart, moved.text.split('. ')[0]], [true, '3000 archived images are left out: from before the camera was moved']);
assert.ok(stock({ archived: 0, earlier: 1 }).text.includes('There are no archived images since then.'));
const uncalibrated = stock({ problem: 'The dials are not calibrated. Calibrate them first', images: 3 });
assert.deepStrictEqual([uncalibrated.canStart, uncalibrated.canDelete], [false, true]);
assert.ok(stock({ images: 117, outdated: 117 }).text.includes('117 of these have values of an earlier calibration. The next run replaces them'));

const counts = (values) => ({ added: 0, read: 32, left_out: 0, compared: 32, contradicts: 0, misfit: false, ...values });
const run = (values) => call('labellingResult', {
    state: 'done', problem: null, added: 5, replaced: 0, skipped: 0, calibrated: ['analog_1', 'analog_2'],
    dials: { analog_1: counts({}), analog_2: counts({ added: 5, compared: 0 }) }, ...values });
assert.deepStrictEqual(run({}), {
    look: '', title: '5 dial images added',
    lines: ['Dial 1: 0 added, 0 of 32 readings left out.', 'Dial 2: 5 added, 0 of 32 readings left out.'],
});
const misfit = run({ dials: { analog_1: counts({ left_out: 32, contradicts: 32, misfit: true }), analog_2: counts({}) } });
assert.strictEqual(misfit.look, 'check');
assert.ok(misfit.lines[2].startsWith('Dial 1 contradicts dial 2 in 32 of 32 images. Its calibration does not fit.'));
assert.strictEqual(run({ calibrated: ['analog_2'] }).lines[0], 'Dial 1: no calibration that fits.');
assert.strictEqual(run({ state: 'stopped' }).title, 'Stopped. 5 dial images added');
const early = run({ state: 'failed', problem: 'No space left on device', replaced: 1, skipped: 2 });
assert.deepStrictEqual([early.look, early.title, early.lines[0], early.lines[1]], ['fault', 'The run ended early',
    'No space left on device. 5 dial images added.', '1 image of an earlier calibration deleted.']);

// ----- Seeds and numbers -----

assert.deepStrictEqual(call('parseSeeds', '42, 67,69'), [42, 67, 69]);
for (const text of ['', ' , ', '42, x', '4x', '-1', '1.5', '4294967296']) assert.strictEqual(call('parseSeeds', text), null, text);
assert.deepStrictEqual([0.0003, 1, 0.1, 0.00000012].map((rate) => call('formatRate', rate)), ['0.0003', '1', '0.1', '0.00000012']);
assert.deepStrictEqual([59, 95, 7500].map((seconds) => call('formatDuration', seconds)), ['59 s', '1 min 35 s', '2 h 5 min']);
assert.strictEqual(call('secondsLeft', { epoch_duration: 10, current_epoch: 5, total_epochs: 20, current_config: 2, total_configs: 3 }), 350);

// ----- State -----

const config = { model_type: 'arrows', architecture: 'resnet18', architecture_display: 'ResNet-18', resolution: 128, seeds: [1, 2], epochs: 3 };
const status = (state, waiting = 0, more = {}) => ({
    training: state && { job_id: 'j', status: state, config, progress: { current_epoch: 2, total_epochs: 3, current_config: 1, total_configs: 2 }, ...more },
    queue: Array(waiting).fill(config), queue_limit: 200,
});
const state = (...args) => call('trainingState', status(...args));
assert.strictEqual(call('trainingState', null).key, 'unknown');
assert.deepStrictEqual([state(null).title, state(null).look], ['No training is running', '']);
assert.deepStrictEqual([state('running').title, state('running').lines], ['Training is running', ['ResNet-18, dials, 128 px: epoch 2 of 3, seed 1 of 2.']]);
assert.strictEqual(state('pending', 1).title, 'Training is running, 1 job waiting');
assert.strictEqual(state('running').key, state('running', 5).key, 'progress is not announced');
assert.deepStrictEqual([state('completed').title, state('completed').look], ['No training is running', '']);
const failed = state('failed', 0, { error: 'Out of memory' });
assert.deepStrictEqual([failed.look, failed.title, failed.logOf], ['fault', 'The last training failed', 'j']);
assert.ok(failed.lines[0].includes('Out of memory'));

// ----- Matrix -----

const results = (accepted, problems) => [
    ...Array(accepted).fill({ name: 'ok', problem: '' }), ...problems.map((problem, i) => ({ name: 'job ' + i, problem, benchmark: i === problems.length - 1 }))];
assert.strictEqual(call('matrixProblem', results(3, [])), null);
const partial = call('matrixProblem', results(30, ['The training queue is full', 'The training queue is full']));
assert.deepStrictEqual(partial, {
    look: 'check',
    title: 'Only 30 of 32 jobs were accepted',
    lines: ['2 jobs are not in the queue: The training queue is full.', 'The automatic benchmark will not run.'],
    refused: ['job 0', 'job 1'],
});
const tooFast = call('matrixProblem', results(0, ['try again in 9 s', 'try again in 8 s']));
assert.strictEqual(tooFast.title, 'None of the 2 jobs was accepted');
assert.strictEqual(tooFast.lines.length, 2, 'one reason and the benchmark');

// ----- Queue: the server knows jobs only by position, which changes while the list is on the screen -----

async function remove(shownAt, job, queueNow) {
    const requests = [];
    const page = load(['training.js'], {
        fetch: async (url, options = {}) => {
            requests.push([options.method || 'GET', url]);
            return { ok: true, status: 200, json: async () => ({ success: true, training: null, benchmark: null, queue: queueNow, queue_limit: 200 }) };
        },
    });
    page.run('pollTrainingStatus = () => {};');
    await page.run(`removeFromQueue(${shownAt}, ${JSON.stringify(job)})`);
    return requests.filter(([method]) => method === 'DELETE').map(([, url]) => url);
}

(async () => {
    const [a, b, c] = [1, 2, 3].map((seed) => ({ ...config, seeds: [seed] }));
    assert.deepStrictEqual(await remove(1, b, [a, b, c]), ['/api/training/queue/1']);
    assert.deepStrictEqual(await remove(1, b, [b, c]), ['/api/training/queue/0'], 'the queue has moved on');
    assert.deepStrictEqual(await remove(0, a, [b, c]), [], 'the job has started: remove no other');
    console.log('training page: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
