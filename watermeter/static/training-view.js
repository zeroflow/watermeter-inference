/*
 * What the Training page says: bars, training state, result of a matrix. Pure functions without access to the page,
 * so that a unit test can run them.
 */
'use strict';

/** A class with fewer labelled images is marked: digits, NAN and each whole-number group of dial values (D12). */
const MIN_IMAGES = 50;

const DIGITS = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];
const TYPE_NAMES = { digits: 'digits', arrows: 'dials' };

/** "1 job", "2 jobs" */
function plural(count, noun) {
    return count + ' ' + noun + (count === 1 ? '' : 's');
}

// ----- Images per class -----

function withShares(rows) {
    const most = Math.max(...rows.map((row) => row.count), 1);
    return rows.map((row) => ({ ...row, share: row.count / most }));
}

/** Bars of the digits. NAN is not on their scale: it often has many times the images of a digit. */
function digitBars(counts) {
    const rows = DIGITS.map((name) => ({ name, count: counts[name] || 0, low: (counts[name] || 0) < MIN_IMAGES }));
    const nan = counts.NAN || 0;
    return {
        rows: withShares(rows),
        nan: { count: nan, low: nan < MIN_IMAGES },
        total: rows.reduce((sum, row) => sum + row.count, nan),
    };
}

/** Bars of the dial values, one per whole number. Their tenths share one scale and carry no marks. */
function dialBars(counts) {
    const tenths = withShares(DIGITS.flatMap((whole) => DIGITS.map((tenth) => {
        const name = whole + '.' + tenth;
        return { name, count: counts[name] || 0 };
    })));
    const rows = DIGITS.map((whole, i) => {
        const own = tenths.slice(i * 10, i * 10 + 10);
        const count = own.reduce((sum, row) => sum + row.count, 0);
        return { name: whole + '.x', count, low: count < MIN_IMAGES, tenths: own };
    });
    return { rows: withShares(rows), total: rows.reduce((sum, row) => sum + row.count, 0) };
}

// ----- Labels of the calibration -----

/** What is there before a run, from an answer of /api/training-data/calibrated/status without a run. */
function labellingStock(status) {
    const { archived, earlier = 0, images, outdated, problem } = status.stock;
    const lines = [];
    if (problem) lines.push(problem + '.');
    if (earlier) {
        lines.push(plural(earlier, 'archived image') + (earlier === 1 ? ' is' : ' are')
            + ' left out: from before the camera was moved.');
    }
    if (!archived && earlier) {
        lines.push('There are no archived images since then.');
    } else if (!archived) {
        lines.push('There are no archived images. Set archive_raw_images: true under alignment in the configuration'
            + ' and let the app read for some days.');
    } else {
        lines.push(plural(archived, 'image') + ' in the archive.' + (archived > status.limit
            ? ' A run uses ' + status.limit + ' of them, spread over the whole time.' : ''));
    }
    lines.push(images ? plural(images, 'dial image') + (images === 1 ? ' is' : ' are') + ' labelled by the calibration.'
        : 'No dial image is labelled by the calibration yet.');
    if (outdated) {
        lines.push(outdated + ' of these ' + (outdated === 1 ? 'has a value' : 'have values')
            + ' of an earlier calibration. The next run replaces them with images from the archive.');
    }
    return { text: lines.join(' '), canStart: !problem && archived > 0, canDelete: images > 0 };
}

/** "analog_2" is "Dial 2" */
function dialName(id) {
    return 'Dial ' + String(id).replace(/^analog_/, '');
}

/** What a run did: look, title and lines. */
function labellingResult(result) {
    const dials = Object.keys(result.dials);
    const lines = [];
    const added = plural(result.added, 'dial image') + ' added';
    if (result.problem) lines.push(result.problem + '. ' + added + '.');
    if (result.replaced) lines.push(plural(result.replaced, 'image') + ' of an earlier calibration deleted.');
    dials.forEach((id) => {
        const { added: own, read, left_out: left } = result.dials[id];
        lines.push(dialName(id) + ': ' + (result.calibrated.includes(id)
            ? own + ' added, ' + left + ' of ' + plural(read, 'reading') + ' left out' : 'no calibration that fits') + '.');
    });
    if (result.skipped) lines.push(plural(result.skipped, 'archived image') + ' could not be used: damaged, or the meter was not found.');
    const misfits = dials.filter((id) => result.dials[id].misfit);
    misfits.forEach((id) => {
        const { contradicts, compared } = result.dials[id];
        lines.push(dialName(id) + ' contradicts ' + dialName(dials[dials.indexOf(id) + 1]).toLowerCase() + ' in ' + contradicts
            + ' of ' + compared + ' images. Its calibration does not fit. Calibrate the dials again, then run this again.');
    });
    const failed = result.state === 'failed';
    const title = failed ? 'The run ended early' : result.state === 'stopped' ? 'Stopped. ' + added : added;
    return { look: failed ? 'fault' : misfits.length ? 'check' : '', title, lines };
}

// ----- Input -----

/** The seeds of a comma-separated list, or null if a part is not a whole number that the training accepts. */
function parseSeeds(text) {
    const parts = String(text).split(',').map((part) => part.trim()).filter((part) => part !== '');
    if (!parts.length || !parts.every((part) => /^\d{1,10}$/.test(part) && Number(part) < 2 ** 32)) return null;
    return parts.map(Number);
}

// ----- State of the training -----

function jobName(config) {
    const name = config.architecture_display || config.architecture || 'Unknown model';
    return name + ', ' + (TYPE_NAMES[config.model_type] || config.model_type) + ', ' + config.resolution + ' px';
}

function waitingText(count) {
    return count ? plural(count, 'job') + (count === 1 ? ' is' : ' are') + ' waiting.' : '';
}

/**
 * The one status beside the start button, from an answer of /api/training/status (null: none yet).
 * key changes only when there is something new to announce, not with every epoch.
 */
function trainingState(status) {
    if (!status) return { key: 'unknown', look: '', title: 'Asking for the state of the training', lines: [] };
    const job = status.training;
    const waiting = (status.queue || []).length;
    const name = job ? jobName(job.config || {}) : '';
    const id = job ? job.job_id : '';
    if (job && (job.status === 'running' || job.status === 'pending')) {
        const progress = job.progress || {};
        const seeds = progress.total_configs > 1
            ? ', seed ' + progress.current_config + ' of ' + progress.total_configs : '';
        return {
            key: 'running ' + id,
            look: '',
            title: waiting ? 'Training is running, ' + plural(waiting, 'job') + ' waiting' : 'Training is running',
            lines: [name + ': epoch ' + (progress.current_epoch || 0) + ' of ' + progress.total_epochs + seeds + '.'],
        };
    }
    const more = waitingText(waiting);
    if (job && job.status === 'failed') {
        return {
            key: 'failed ' + id,
            look: 'fault',
            title: 'The last training failed',
            lines: [name + '. ' + (job.error || 'The server gave no reason.'), more || 'No training is running.'],
            logOf: id,
        };
    }
    const last = { completed: 'The last one finished: ', cancelled: 'The last one was cancelled: ' }[job && job.status];
    return {
        key: 'idle ' + id + ' ' + (job ? job.status : ''),
        look: '',
        title: 'No training is running',
        lines: [last ? last + name + '.' : '', more].filter(Boolean),
    };
}

// ----- Result of a matrix -----

/**
 * What to say after submitting a matrix, or null if every job was accepted.
 * results: [{ name, benchmark, problem }], problem is empty for an accepted job.
 */
function matrixProblem(results) {
    const refused = results.filter((result) => result.problem);
    if (!refused.length) return null;
    const reasons = new Map(); // "try again in 9 s" and "... 8 s" are one reason
    refused.forEach(({ problem }) => {
        const key = problem.replace(/\d+ s\b/g, 's');
        reasons.set(key, { problem, count: (reasons.get(key) || { count: 0 }).count + 1 });
    });
    const accepted = results.length - refused.length;
    const lines = [...reasons.values()].map(({ problem, count }) => (
        plural(count, 'job') + (count === 1 ? ' is' : ' are') + ' not in the queue: ' + problem.replace(/\.?$/, '.')
    ));
    if (refused.some((result) => result.benchmark)) lines.push('The automatic benchmark will not run.');
    return {
        look: 'check',
        title: accepted
            ? 'Only ' + accepted + ' of ' + results.length + ' jobs were accepted'
            : 'None of the ' + plural(results.length, 'job') + ' was accepted',
        lines,
        refused: refused.map((result) => result.name),
    };
}

// ----- Numbers -----

function formatDuration(seconds) {
    const total = Math.round(seconds);
    if (total < 60) return total + ' s';
    const minutes = Math.floor(total / 60);
    if (minutes < 60) return minutes + ' min ' + (total % 60) + ' s';
    return Math.floor(minutes / 60) + ' h ' + (minutes % 60) + ' min';
}

/** 0.0003 instead of 3e-4, which the field for the learning rate does not accept. */
function formatRate(rate) {
    return rate.toFixed(8).replace(/\.?0+$/, '');
}

/** Seconds left when all epochs of all seeds take as long as the last one, or null. */
function secondsLeft(progress) {
    if (!progress.epoch_duration) return null;
    const seedsLeft = (progress.total_configs || 1) - (progress.current_config || 1);
    const epochs = progress.total_epochs - (progress.current_epoch || 0) + seedsLeft * progress.total_epochs;
    return epochs * progress.epoch_duration;
}
