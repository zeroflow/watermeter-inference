/*
 * Training page: images per class, more data, training runs and models.
 * Helpers are in training-common.js, the wording of states and results in training-view.js.
 */
'use strict';

const POLL_EVERY_MS = 2000;
const POLL_TIMEOUT_MS = 10000;
const MODELS_SHOWN = 15; // the rest of a long list needs a click

// ============================================================================
// Images per class
// ============================================================================

let labelledImages = {}; // per type; the model list compares it with the images of a training
let statsLoaded = false;

function barCells(row) {
    const bar = el('i');
    bar.style.width = (row.share * 100).toFixed(1) + '%';
    return [
        el('span', { textContent: row.name }),
        el('span', { className: 'track' }, bar),
        el('span', { textContent: row.count + (row.low ? ' few' : '') }),
    ];
}

function barRow(row) {
    return el('div', { className: row.low ? 'low' : '' }, ...barCells(row));
}

function dialGroup(row) {
    return el('details', {},
        el('summary', { className: row.low ? 'low' : '' }, ...barCells(row)),
        el('div', { className: 'tenths' }, ...row.tenths.map(barRow)));
}

function showStats(data) {
    const digits = digitBars(data.ground_truth.digits || {});
    const dials = dialBars(data.ground_truth.arrows || {});
    const total = digits.total + dials.total;
    labelledImages = { digits: digits.total, arrows: dials.total };

    const none = (page) => el('p', { textContent: 'No labelled images of ' + page + ' yet.' });
    byId('digits-stats').replaceChildren(...(digits.total ? [
        el('div', { className: 'wm-bars' }, ...digits.rows.map(barRow)),
        el('p', { className: digits.nan.low ? 'few' : '' },
            'NAN, not on this scale: ',
            el('span', { className: 'wm-num', textContent: digits.nan.count + (digits.nan.low ? ' few' : '') })),
    ] : [none('digits')]));
    const open = [...document.querySelectorAll('#arrows-stats details')].map((group) => group.open);
    byId('arrows-stats').replaceChildren(dials.total
        ? el('div', { className: 'wm-bars' }, ...dials.rows.map(dialGroup)) : none('dials'));
    document.querySelectorAll('#arrows-stats details').forEach((group, i) => { group.open = Boolean(open[i]); });

    byId('stats-minimum').textContent = '"few" marks a class with fewer than ' + MIN_IMAGES
        + ' images. For dials it counts all images of a whole number.';
    byId('total-labeled').textContent = total;
    byId('total-unlabeled').textContent = (data.unlabeled.digits || 0) + (data.unlabeled.arrows || 0);
    byId('stats-message').hidden = true;
    byId('stats').hidden = total === 0;
    byId('stats-minimum').hidden = total === 0;
    byId('stats-totals').hidden = false;
    byId('introduction').hidden = total > 0;
    if (!statsLoaded) byId('add-data').open = total === 0; // later it stays as the user left it
    statsLoaded = true;
}

async function loadTrainingStats() {
    const answer = await api('/api/training-data/stats');
    if (answer.ok) {
        showStats(answer.data);
        renderModels(); // compares with the number of images
        return;
    }
    byId('stats-message').textContent = 'The images could not be counted. ' + answer.problem + ' Reload the page to try again.';
    byId('stats-message').hidden = false;
}

async function deleteDuplicates() {
    if (!confirm('Delete near-duplicates of the images that wait to be labelled?\n\n'
        + 'One image of each group stays. Labelled images are not touched. This cannot be undone.')) return;
    await whileBusy(byId('dedup-btn'), 'Looking for duplicates', async () => {
        const status = byId('dedup-status');
        const answer = await postJson('/api/training-data/dedup', {});
        if (!answer.ok) {
            showStatus(status, 'fault', 'The search for duplicates failed', answer.problem);
            return;
        }
        const { digits, arrows } = answer.data.results;
        const removed = digits.removed + arrows.removed;
        const errors = digits.errors + arrows.errors;
        if (removed || errors) {
            showStatus(status, errors ? 'check' : '', plural(removed, 'duplicate') + ' deleted',
                digits.removed + ' of digits, ' + arrows.removed + ' of dials.',
                errors ? plural(errors, 'image') + ' could not be checked or deleted. The container log says why.' : '');
            loadTrainingStats();
        } else {
            showStatus(status, '', 'No duplicates found');
        }
    });
}

// ============================================================================
// Add data: upload
// ============================================================================

function uploadTrainingData(event) {
    event.preventDefault();
    const input = byId('training-data-zip');
    const status = byId('upload-status');
    const button = byId('upload-data-btn');
    const bar = byId('upload-progress-bar');
    const file = input.files[0];
    if (!file || !/\.zip$/i.test(file.name)) {
        showStatus(status, 'fault', file ? file.name + ' is not a ZIP file' : 'No file chosen', 'Choose a ZIP file first.');
        input.focus();
        return;
    }
    const form = new FormData();
    form.append('file', file);
    form.append('type', byId('data-type-select').value);

    const showProgress = (percent) => {
        bar.value = percent;
        byId('upload-progress-text').textContent = percent < 100 ? percent + ' %' : 'Sorting the images';
    };
    const finish = () => {
        byId('upload-progress').hidden = true;
        button.disabled = false;
        button.textContent = 'Upload ZIP';
    };
    button.disabled = true;
    button.textContent = 'Uploading';
    clearStatus(status);
    showProgress(0);
    byId('upload-progress').hidden = false;

    const xhr = new XMLHttpRequest(); // fetch() does not report the progress of an upload
    xhr.open('POST', '/api/training-data/upload');
    xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable) showProgress(Math.round(evt.loaded / evt.total * 100));
    };
    xhr.onload = () => {
        finish();
        let data = null;
        try {
            data = JSON.parse(xhr.responseText);
        } catch (error) {} // not JSON: problemOf names the status
        if (xhr.status === 200 && data) {
            showStatus(status, '', 'Upload finished', data.message + '.');
            input.value = '';
            loadTrainingStats();
        } else {
            showStatus(status, 'fault', 'The upload failed', problemOf(data, xhr.status));
        }
    };
    xhr.onerror = () => {
        finish();
        showStatus(status, 'fault', 'The upload failed', 'The connection was lost. Nothing is known about the images; check the counts above.');
    };
    xhr.send(form);
}

// ============================================================================
// Add data: labels of the calibration
// ============================================================================

let labellingTimer = null;
let labelledByCalibration = 0;

/** Shows a run until it ends. Also called once at the start: one may run, or have ended, since before the page was loaded. */
async function followLabelling(started) {
    clearTimeout(labellingTimer);
    const answer = await api('/api/training-data/calibrated/status');
    if (!answer.ok) {
        if (started) { // the run goes on without the page
            labellingTimer = setTimeout(followLabelling, POLL_EVERY_MS, true);
        } else {
            showStatus(byId('labelling-status'), 'fault', 'The state of the archive is not known', answer.problem);
        }
        return;
    }
    const { running, stopping, done, total, result, stock } = answer.data;
    if (running && byId('labelling-progress').hidden) byId('add-data').open = true;
    const hadFocus = document.activeElement === byId('labelling-stop-btn');
    byId('labelling-progress').hidden = !running;
    byId('labelling-stop-btn').hidden = !running;
    byId('labelling-stop-btn').disabled = stopping;
    byId('labelling-start-btn').hidden = running;
    byId('labelling-delete-btn').hidden = running;
    byId('labelling-stock').hidden = running;
    if (running) {
        byId('labelling-calibrate').hidden = true;
        byId('labelling-bar').max = total || 1;
        byId('labelling-bar').value = done;
        byId('labelling-text').textContent = stopping ? 'Stopping' : done + ' of ' + total;
        labellingTimer = setTimeout(followLabelling, POLL_EVERY_MS, true);
        return;
    }
    const { text, canStart, canDelete } = labellingStock(answer.data);
    labelledByCalibration = stock.images;
    byId('labelling-stock').textContent = text;
    byId('labelling-calibrate').hidden = !stock.calibrate;
    byId('labelling-start-btn').disabled = !canStart;
    byId('labelling-delete-btn').disabled = !canDelete;
    if (hadFocus) byId('labelling-start-btn').focus(); // the button to stop is gone
    if (result) {
        const { look, title, lines } = labellingResult(result);
        showStatus(byId('labelling-status'), look, title, ...lines);
    }
    if (started) loadTrainingStats();
}

async function startLabelling() {
    const answer = await postJson('/api/training-data/calibrated/start', {});
    if (!answer.ok) {
        showStatus(byId('labelling-status'), 'fault', 'No images are labelled', answer.problem);
        return;
    }
    clearStatus(byId('labelling-status'));
    await followLabelling(true);
    byId('labelling-stop-btn').focus(); // the pressed button is gone
}

async function stopLabelling() {
    await postJson('/api/training-data/calibrated/stop', {}); // refused only if the run has just ended
    followLabelling(true);
}

async function deleteLabelling() {
    if (!confirm('Delete ' + (labelledByCalibration === 1 ? 'the dial image that was' : 'all ' + labelledByCalibration + ' dial images that were')
        + ' labelled by the calibration?\n\nImages that you labelled stay. This cannot be undone.')) return;
    const answer = await api('/api/training-data/calibrated', { method: 'DELETE' });
    await followLabelling(true); // first, because it shows the last run
    if (answer.ok) showStatus(byId('labelling-status'), '', plural(answer.data.deleted, 'dial image') + ' deleted');
    else showStatus(byId('labelling-status'), 'fault', 'The images were not deleted', answer.problem);
}

// ============================================================================
// Add data: generated images
// ============================================================================

let generationTimer = null;

async function startGeneration(event) {
    event.preventDefault();
    const answer = await postJson('/api/synthetic/generate', {
        type: byId('synth-type').value,
        count_per_class: Number(byId('synth-count').value),
        seed: Number(byId('synth-seed').value),
    });
    if (!answer.ok) {
        showStatus(byId('synth-status'), 'fault', 'No images are generated', answer.problem);
        return;
    }
    clearStatus(byId('synth-status'));
    followGeneration(true);
}

/** Shows a generation until it ends. Also called once at the start: one may run since before the page was loaded. */
async function followGeneration(started) {
    clearTimeout(generationTimer);
    const answer = await api('/api/synthetic/status');
    if (!answer.ok) { // the generation goes on without the page
        if (started) generationTimer = setTimeout(followGeneration, POLL_EVERY_MS, true);
        return;
    }
    const { running, progress, total, message } = answer.data;
    // After a reload the closed section would hide the progress
    if (running && byId('synth-progress-section').hidden) byId('add-data').open = true;
    byId('synth-progress-section').hidden = !running;
    byId('synth-generate-btn').disabled = running;
    byId('synth-delete-btn').disabled = running;
    if (running) {
        const percent = total > 0 ? Math.round(progress / total * 100) : 0;
        byId('synth-progress-bar').value = percent;
        byId('synth-progress-text').textContent = percent + ' %';
        generationTimer = setTimeout(followGeneration, 1000, true);
    } else if (started) {
        const failed = String(message).startsWith('Error');
        if (failed) showStatus(byId('synth-status'), 'fault', 'The images could not be generated', message.replace(/^Error: /, ''));
        else showStatus(byId('synth-status'), '', 'The images are generated', 'The counts above include them.');
        loadTrainingStats();
    }
}

async function deleteGenerated() {
    const type = byId('synth-type').value;
    const name = { digits: 'digits', arrows: 'dials', both: 'digits and dials' }[type];
    if (!confirm('Delete all generated images of ' + name + '?\n\nPhotos and uploaded images stay. This cannot be undone.')) return;
    await whileBusy(byId('synth-delete-btn'), 'Deleting', async () => {
        const answer = await api('/api/synthetic/' + type, { method: 'DELETE' });
        if (answer.ok) {
            showStatus(byId('synth-status'), '', plural(answer.data.deleted, 'generated image') + ' deleted');
            loadTrainingStats();
        } else {
            showStatus(byId('synth-status'), 'fault', 'The images were not deleted', answer.problem);
        }
    });
}

// ============================================================================
// Architectures
// ============================================================================

let suggested = null; // the suggested architectures with their texts; null until they are loaded
let suggestionsProblem = '';
let suggestionsLoaded = null; // promise, also kept if they could not be loaded

// Names that prettifyModelName cannot derive. Former suggestions stay here, because models were trained with them.
const ARCHITECTURE_LABELS = {
    mobilenetv4_conv_small: 'MobileNetV4 Conv Small',
    mobilenetv4_conv_medium: 'MobileNetV4 Conv Medium',
    hgnetv2_b0: 'HGNetV2 B0',
    efficientnet_lite0: 'EfficientNet-Lite0',
    repvit_m1: 'RepViT M1',
    repvgg_a0: 'RepVGG A0',
    resnet18: 'ResNet-18',
    efficientnetv2_rw_t: 'EfficientNetV2-RW Tiny',
    convnext_nano: 'ConvNeXt Nano',
    mobilenetv3_small_100: 'MobileNetV3 Small',
    efficientnetv2_rw_s: 'EfficientNetV2-RW Small',
    efficientnetv2_rw_m: 'EfficientNetV2-RW Medium',
    resnext50_32x4d: 'ResNeXt-50 32×4d',
    convnextv2_tiny: 'ConvNeXt-V2 Tiny',
};

// Convert a timm model name to a human-friendly display name
// e.g. "convnextv2_base.fcmae_ft_in22k_in1k" -> "ConvNeXtV2 Base"
function prettifyModelName(timmName) {
    if (!timmName) return ''; // the shipped bootstrap models have no timm name

    if (ARCHITECTURE_LABELS[timmName]) return ARCHITECTURE_LABELS[timmName];

    // Strip training recipe suffix (everything after first dot)
    let name = timmName.split('.')[0];

    // Known family mappings (order matters — check longer prefixes first)
    const families = [
        ['efficientnetv2_rw_', 'EfficientNetV2-RW '],
        ['efficientnet_lite', 'EfficientNet-Lite'],
        ['efficientnetv2_', 'EfficientNetV2-'],
        ['efficientnet_', 'EfficientNet-'],
        ['mobilenetv4_', 'MobileNetV4 '],
        ['mobilenetv3_', 'MobileNetV3 '],
        ['mobilenetv2_', 'MobileNetV2 '],
        ['mobileone_', 'MobileOne '],
        ['convnextv2_', 'ConvNeXt-V2 '],
        ['convnext_', 'ConvNeXt '],
        ['resnext50_', 'ResNeXt-50 '],
        ['resnext101_', 'ResNeXt-101 '],
        ['resnetv2_', 'ResNetV2-'],
        ['resnet', 'ResNet-'],
        ['repvgg_', 'RepVGG '],
        ['repvit_', 'RepViT '],
        ['hgnetv2_', 'HGNetV2 '],
        ['regnetx_', 'RegNetX-'],
        ['regnety_', 'RegNetY-'],
        ['densenet', 'DenseNet-'],
        ['ghostnet_', 'GhostNet '],
        ['edgenext_', 'EdgeNeXt '],
        ['lcnet_', 'LCNet '],
        ['tinynet_', 'TinyNet-'],
        ['mnasnet_', 'MnasNet '],
        ['seresnext', 'SE-ResNeXt-'],
    ];

    for (const [prefix, label] of families) {
        if (name.startsWith(prefix)) {
            let suffix = name.slice(prefix.length);
            // Capitalize first letter of suffix
            suffix = suffix.charAt(0).toUpperCase() + suffix.slice(1);
            // Replace underscores with spaces
            suffix = suffix.replace(/_/g, ' ');
            return label + suffix;
        }
    }

    // Fallback: capitalize first char, replace underscores with spaces
    name = name.replace(/_/g, ' ');
    return name.charAt(0).toUpperCase() + name.slice(1);
}

/** The suggestions whose name contains all words. Compares like the search of the server (architectures.py). */
function matchingSuggestions(query) {
    const plain = (text) => text.toLowerCase().replace(/×/g, 'x').replace(/[-_]/g, '');
    const words = query.split(/\s+/).map(plain).filter(Boolean);
    return (suggested || []).filter((entry) => words.every((word) => plain(entry.name).includes(word)));
}

/** The line above the list, which is also announced. Empty for the plain list of suggestions. */
function searchSummary(query, count, found, problem) {
    if (!query) return suggested ? '' : suggestionsProblem || 'Loading the architectures';
    if (problem) return problem;
    if (found === undefined) return 'Type at least two characters';
    if (found === null) return 'Searching';
    return count ? plural(count, 'architecture') + ' found' : 'No architecture found';
}

/** Loads the suggestions. Without them the default can still be trained, but no group can be added. */
async function loadSuggestions() {
    const answer = await api('/api/models/architectures');
    if (answer.ok && Array.isArray(answer.data)) suggested = answer.data;
    else suggestionsProblem = 'The suggested architectures were not loaded. ' + answer.problem;
    document.querySelectorAll('#matrix-groups button').forEach((button) => { button.disabled = !suggested; });
}

/**
 * A text field with a list of architectures: the suggested ones by group, and all others that match while typing.
 * Up, Down, Enter and Escape work as in a select box; the focus stays in the field.
 */
function initCombobox(input, list, status, { onPick, restingText }) {
    let searchTimer = null;
    let active = -1;
    let shown = ''; // the query of the list

    const options = () => [...list.querySelectorAll('[role="option"]')];

    function close() {
        clearTimeout(searchTimer);
        list.hidden = true;
        active = -1;
        input.setAttribute('aria-expanded', 'false');
        input.removeAttribute('aria-activedescendant');
        status.textContent = '';
    }

    function setActive(index) {
        const all = options();
        if (!all.length) return;
        active = (index + all.length) % all.length;
        all.forEach((option, i) => option.setAttribute('aria-selected', String(i === active)));
        all[active].scrollIntoView({ block: 'nearest' });
        input.setAttribute('aria-activedescendant', all[active].id);
    }

    // All texts are part of the option, so that a screen reader reads them too. Full stops make it pause.
    function option({ name, facts, text }) {
        const label = prettifyModelName(name);
        return el('div', { data: { value: name, label }, attr: { role: 'option', 'aria-selected': 'false' } },
            el('span', {}, el('b', { textContent: label }), ' ', el('span', { className: 'wm-muted', textContent: name }),
                el('span', { className: 'visually-hidden', textContent: '. ' })),
            el('span', { textContent: facts }),
            text ? el('span', { className: 'wm-muted', textContent: text }) : null);
    }

    const heading = (text) => el('div', { className: 'heading', textContent: text, attr: { role: 'presentation' } });

    /** found: the answer of a search, null while it runs, undefined without one. problem: why there is no answer. */
    function open(query, found, problem) {
        shown = query;
        const picks = matchingSuggestions(query);
        const others = (found || []).filter((entry) => !picks.some((pick) => pick.name === entry.name));
        const summary = searchSummary(query, picks.length + others.length, found, problem);
        const nodes = summary ? [heading(summary)] : [];
        [...new Set(picks.map((entry) => entry.group))].forEach((group) => {
            nodes.push(heading(group), ...picks.filter((entry) => entry.group === group).map(option));
        });
        if (others.length) nodes.push(...(picks.length ? [heading('Others')] : []), ...others.map(option));
        list.replaceChildren(...nodes);
        options().forEach((node, i) => { node.id = list.id + '-' + i; });
        active = -1;
        list.scrollTop = 0;
        input.removeAttribute('aria-activedescendant');
        list.hidden = false;
        input.setAttribute('aria-expanded', 'true');
        if (status.textContent !== summary) status.textContent = summary;
    }

    async function search(query) {
        const answer = await api('/api/models/architectures?q=' + encodeURIComponent(query));
        if (list.hidden || input.value.trim() !== query) return; // an older question
        const found = answer.ok && Array.isArray(answer.data) ? answer.data : [];
        open(query, found, answer.ok ? '' : answer.problem);
    }

    function pick(node) {
        close();
        onPick(node.dataset.value, node.dataset.label);
        input.value = restingText();
    }

    function showCurated() {
        input.select();
        open('');
    }

    suggestionsLoaded.then(() => { if (!list.hidden && !shown) open(''); });
    input.addEventListener('focus', showCurated);
    input.addEventListener('click', () => { if (list.hidden) showCurated(); });
    input.addEventListener('input', () => {
        clearTimeout(searchTimer);
        const query = input.value.trim();
        open(query, query.length < 2 ? undefined : null);
        if (query.length >= 2) searchTimer = setTimeout(search, 300, query);
    });
    input.addEventListener('keydown', (evt) => {
        if (evt.key === 'ArrowDown' || evt.key === 'ArrowUp') {
            evt.preventDefault();
            if (list.hidden) open('');
            setActive(evt.key === 'ArrowDown' ? active + 1 : Math.max(active, 0) - 1);
        } else if (evt.key === 'Enter') {
            evt.preventDefault(); // Enter must not start a training with the architecture chosen before
            if (!list.hidden && active >= 0) pick(options()[active]);
        } else if (evt.key === 'Escape' && !list.hidden) {
            evt.preventDefault();
            close();
            input.value = restingText();
        }
    });
    list.addEventListener('mousedown', (evt) => evt.preventDefault()); // the field keeps the focus
    list.addEventListener('click', (evt) => {
        const node = evt.target.closest('[role="option"]');
        if (node) pick(node);
    });
    input.addEventListener('blur', () => {
        close();
        input.value = restingText();
    });
}

// ============================================================================
// Training form
// ============================================================================

let architecture = 'resnet18';
let matrixArchitectures = []; // [{ value, label }]
let trainingStatus = null; // last answer of /api/training/status
let submitting = false;

const isMatrix = () => document.querySelector('input[name="training-mode-select"]:checked').value === 'matrix';
const checkedValues = (id) => [...document.querySelectorAll('#' + id + ' input:checked')].map((box) => box.value);

function matrixJobs() {
    const jobs = [];
    for (const type of checkedValues('matrix-model-types')) {
        for (const { value } of matrixArchitectures) {
            for (const resolution of checkedValues('matrix-resolutions')) jobs.push({ type, architecture: value, resolution });
        }
    }
    return jobs;
}

/** Jobs that can still be started or queued. */
function freePlaces() {
    if (!trainingStatus) return Infinity;
    const running = trainingStatus.training && trainingStatus.training.status === 'running';
    return trainingStatus.queue_limit - trainingStatus.queue.length + (running ? 0 : 1);
}

/** Shows the fields that belong to the chosen mode, and what the start button will do. */
function updateForm() {
    const matrix = isMatrix();
    document.querySelectorAll('.single-only').forEach((part) => { part.hidden = matrix; });
    document.querySelectorAll('.matrix-only').forEach((part) => { part.hidden = !matrix; });
    const types = matrix ? checkedValues('matrix-model-types') : [byId('model-type').value];
    const dials = types.includes('arrows');
    byId('training-mode-group').hidden = !dials;
    byId('step-size-group').hidden = !dials || byId('training-mode').value !== 'discrete';

    const count = matrixJobs().length;
    if (matrix) {
        const seeds = parseSeeds(byId('seeds').value) || [];
        byId('matrix-count').textContent = plural(count, 'job') + ': ' + plural(types.length, 'type') + ' × '
            + plural(matrixArchitectures.length, 'architecture') + ' × '
            + plural(checkedValues('matrix-resolutions').length, 'resolution') + ', ' + plural(seeds.length, 'model') + ' each';
        const free = freePlaces();
        byId('matrix-limit-note').hidden = count <= free;
        byId('matrix-limit-note').textContent = 'Only ' + free + ' of them fit into the queue.';
    }
    if (submitting) return;
    const job = trainingStatus && trainingStatus.training;
    const busy = job && (job.status === 'running' || job.status === 'pending');
    let label = busy ? 'Add to the queue' : 'Start training';
    if (matrix && count) label = busy ? 'Add ' + plural(count, 'job') + ' to the queue' : 'Start ' + plural(count, 'job');
    if (byId('start-training-btn').textContent !== label) byId('start-training-btn').textContent = label;
}

function addArchitecture(value, label) {
    if (!matrixArchitectures.some((chosen) => chosen.value === value)) matrixArchitectures.push({ value, label });
    renderTags();
}

function renderTags() {
    byId('matrix-arch-tags').replaceChildren(...matrixArchitectures.map((chosen, i) => {
        const button = el('button', { type: 'button', className: 'wm-btn small', attr: { 'aria-label': 'Remove ' + chosen.label } },
            el('span', { textContent: chosen.label }), byId('icon-x').content.cloneNode(true));
        button.addEventListener('click', () => {
            matrixArchitectures = matrixArchitectures.filter((other) => other !== chosen);
            renderTags();
            const buttons = byId('matrix-arch-tags').querySelectorAll('button');
            (buttons[Math.min(i, buttons.length - 1)] || document.querySelector('#matrix-groups button')).focus();
        });
        return el('li', {}, button);
    }));
    updateForm();
}

/** The values that all jobs share, or null after marking the field that is wrong. */
function sharedConfig() {
    const seeds = parseSeeds(byId('seeds').value);
    wmNumber.mark(byId('seeds'), seeds ? '' : 'Enter whole numbers, separated by commas, such as 42, 67, 69.');
    const rate = wmNumber.read(byId('learning-rate'), { min: 0.000001, max: 1 });
    if (!seeds || rate === null) {
        byId(seeds ? 'learning-rate' : 'seeds').focus();
        return null;
    }
    return { seeds, epochs: Number(byId('epochs').value), learning_rate: rate, batch_size: 16 };
}

function jobConfig(type, name, resolution, shared, notes, benchmark) {
    const config = {
        ...shared,
        model_type: type,
        architecture: name,
        architecture_display: prettifyModelName(name),
        resolution: Number(resolution),
        notes,
        auto_benchmark: benchmark,
    };
    if (type === 'arrows') {
        config.step_size = Number(byId('step-size').value);
        config.training_mode = byId('training-mode').value;
    }
    return config;
}

async function startTraining(event) {
    event.preventDefault();
    if (submitting) return;
    const shared = sharedConfig();
    if (!shared) return;
    const notes = byId('notes').value;
    let configs;
    if (isMatrix()) {
        const jobs = matrixJobs();
        if (!jobs.length) {
            showProblem({ look: 'check', title: 'Not started', lines: ['Choose at least one type, one architecture and one resolution.'] });
            return;
        }
        configs = jobs.map((job, i) => jobConfig(
            job.type, job.architecture, job.resolution, shared, notes ? '[Matrix] ' + notes : '[Matrix]', i === jobs.length - 1));
    } else {
        configs = [jobConfig(byId('model-type').value, architecture, byId('resolution').value, shared, notes, byId('auto-benchmark').checked)];
    }
    submitting = true;
    const resume = pauseButton(byId('start-training-btn'));
    showProblem(null);
    try {
        await submitJobs(configs, isMatrix());
    } finally {
        submitting = false;
        resume();
        updateForm();
        pollTrainingStatus();
    }
}

async function submitJobs(configs, matrix) {
    const results = [];
    let answer;
    for (const config of configs) {
        byId('start-training-btn').textContent = matrix ? 'Sending job ' + (results.length + 1) + ' of ' + configs.length : 'Starting';
        answer = await postJson('/api/training/start', config);
        results.push({ name: jobName(config), benchmark: config.auto_benchmark, problem: answer.problem });
    }
    if (matrix) {
        const problem = matrixProblem(results);
        if (problem) showProblem(problem);
        else showMessage('All ' + plural(results.length, 'job') + (results.length === 1 ? ' was' : ' were') + ' accepted.');
    } else if (!answer.ok) {
        showProblem({ look: 'check', title: 'Not started', lines: [answer.problem] });
    } else {
        showMessage(answer.data.queued ? 'The training waits at position ' + answer.data.queue_position + ' of the queue.' : 'The training has started.');
    }
}

// ============================================================================
// State of training and benchmark
// ============================================================================

let submitProblem = null; // stays beside the start button until the next attempt
let announcedKey = null;
let pollTimer = null;
let pollRun = 0;
let failedPolls = 0;
let cancelledJob = null;
let lastTraining = null;
let lastBenchmark = null;
let shownState = '';

function showProblem(problem) {
    submitProblem = problem;
    renderState();
}

/** One status: what became of the last attempt to start, else the state of the training. */
function renderState() {
    let state = trainingState(trainingStatus);
    if (failedPolls >= 2) {
        state = { key: 'lost', look: 'check', title: 'The state of the training is not known', lines: ['The server does not answer. A running training goes on without this page.'] };
    }
    const shown = submitProblem
        ? { ...submitProblem, key: 'problem ' + submitProblem.title + submitProblem.lines, lines: [...submitProblem.lines, state.title + '.'] }
        : state;
    const text = JSON.stringify(shown);
    if (text === shownState) return; // a rebuilt line would close the list of refused jobs
    shownState = text;
    const extras = [];
    if (shown.refused) {
        const wasOpen = Boolean(document.querySelector('#training-state details[open]'));
        extras.push(el('details', { open: wasOpen }, el('summary', { textContent: 'Jobs that are not in the queue' }),
            el('ul', { className: 'scroll', tabIndex: 0 }, ...shown.refused.map((name) => el('li', { textContent: name })))));
    }
    if (shown.logOf) {
        const button = el('button', { type: 'button', className: 'wm-btn small', textContent: 'Show its log' });
        button.addEventListener('click', () => openLog('Log of the failed training', '/api/training/logs/' + encodeURIComponent(shown.logOf)));
        extras.push(button);
    }
    showStatus(byId('training-state'), shown.look, shown.title, ...shown.lines, ...extras);
    if (shown.key !== announcedKey) {
        if (announcedKey !== null) byId('training-announcer').textContent = [shown.title, ...shown.lines].join('. ');
        announcedKey = shown.key;
    }
}

async function pollTrainingStatus() {
    clearTimeout(pollTimer);
    const run = ++pollRun;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), POLL_TIMEOUT_MS);
    const answer = await api('/api/training/status', { signal: controller.signal });
    clearTimeout(timeout);
    if (run !== pollRun) return; // a newer poll is on its way
    if (answer.ok) {
        failedPolls = 0;
        trainingStatus = answer.data;
        const job = trainingStatus.training;
        // The server calls a job failed when it was cancelled during its last seed
        if (job && job.status === 'failed' && job.job_id === cancelledJob) job.status = 'cancelled';
        showTrainingStatus(answer.data);
    } else {
        failedPolls += 1;
    }
    renderState();
    updateForm();
    if (!document.hidden) pollTimer = setTimeout(pollTrainingStatus, POLL_EVERY_MS);
}

function showTrainingStatus(data) {
    const { training, benchmark } = data;
    const trainingRuns = Boolean(training) && (training.status === 'running' || training.status === 'pending');
    const benchmarkRuns = Boolean(benchmark) && (benchmark.status === 'running' || benchmark.status === 'pending');

    byId('progress-section').hidden = !trainingRuns;
    if (trainingRuns) showProgress(training);
    renderQueue(data.queue);

    byId('benchmark-section').hidden = !benchmarkRuns;
    if (benchmarkRuns) showBenchmark(benchmark);
    document.querySelectorAll('.benchmark-btn').forEach((button) => { button.disabled = benchmarkRuns; });
    byId('benchmark-all-btn').disabled = benchmarkRuns;
    if (benchmark && benchmark.status === 'failed') {
        if (!byId('benchmark-problem').hasChildNodes()) showStatus(byId('benchmark-problem'), 'fault', 'The last benchmark failed', benchmark.model_id + '. ' + (benchmark.error || ''));
    } else {
        clearStatus(byId('benchmark-problem'));
    }

    // Jobs of a queue follow each other faster than the polls: a new job means that the one before has ended
    const trainingKey = training ? training.job_id + ' ' + training.status : '';
    const benchmarkKey = benchmark ? benchmark.job_id + ' ' + benchmark.status : '';
    if (lastTraining !== null && (trainingKey !== lastTraining || benchmarkKey !== lastBenchmark)) loadModels();
    lastTraining = trainingKey;
    lastBenchmark = benchmarkKey;

    const logged = trainingRuns ? training : benchmarkRuns ? benchmark : null;
    byId('log-section').hidden = !logged;
    if (logged) loadLiveLog(logged.job_id, trainingRuns ? 'Log of the training' : 'Log of the benchmark');
}

function setProgress(name, value, max) {
    byId(name + '-text').textContent = value + ' of ' + max;
    byId(name + '-bar').max = Math.max(max, 1);
    byId(name + '-bar').value = value;
}

function showProgress(training) {
    const config = training.config || {};
    const progress = training.progress || {};
    const known = (value, format) => (value === null || value === undefined ? 'not yet' : format(value));
    byId('progress-model-info').textContent = jobName(config) + ', seeds ' + (config.seeds || []).join(', ');
    setProgress('epoch-progress', progress.current_epoch || 0, progress.total_epochs || 0);
    byId('seed-progress').hidden = !(progress.total_configs > 1);
    setProgress('config-progress', progress.current_config || 1, progress.total_configs || 1);
    byId('config-progress-bar').value = (progress.current_config || 1) - 1; // the seeds that are done
    byId('metric-loss').textContent = known(progress.train_loss, (loss) => loss.toFixed(4));
    byId('metric-accuracy').textContent = known(progress.val_accuracy, (accuracy) => accuracy.toFixed(2) + ' %');
    byId('metric-lr').textContent = known(progress.learning_rate, formatRate);
    byId('metric-epoch-duration').textContent = known(progress.epoch_duration, formatDuration);
    byId('metric-eta').textContent = known(secondsLeft(progress), (seconds) => (
        formatDuration(seconds) + ', until ' + wmTime.format(new Date(Date.now() + seconds * 1000).toISOString()).replace(/:\d\d$/, '')
    ));
}

function showBenchmark(benchmark) {
    const progress = benchmark.progress || {};
    byId('benchmark-message').textContent = benchmark.model_id + '. ' + (progress.message || '');
    setProgress('benchmark-class', progress.current_class || 0, progress.total_classes || 0);
    setProgress('benchmark-images', progress.processed_images || 0, progress.total_images || 0);
}

let liveLog = { job: null, lines: 0 };

/** Appends new lines only, so that a selection and the scroll position stay. */
async function loadLiveLog(jobId, title) {
    const viewer = byId('log-viewer');
    byId('log-title').textContent = title;
    if (liveLog.job !== jobId) {
        viewer.textContent = '';
        liveLog = { job: jobId, lines: 0 };
    }
    const answer = await api('/api/training/logs/' + encodeURIComponent(jobId));
    if (!answer.ok || liveLog.job !== jobId) return; // the next job has started meanwhile
    const { logs } = answer.data;
    if (logs.length <= liveLog.lines) return;
    const atEnd = viewer.scrollHeight - viewer.scrollTop <= viewer.clientHeight + 50;
    viewer.append(logs.slice(liveLog.lines).join('\n') + '\n');
    liveLog.lines = logs.length;
    if (atEnd) viewer.scrollTop = viewer.scrollHeight;
}

/** Asks what to cancel: with jobs in the queue there are two answers. Resolves to '', 'one' or 'all'. */
function askWhatToCancel(name, waiting) {
    const dialog = byId('cancel-dialog');
    byId('cancel-dialog-text').textContent = name + '. Its result so far is lost.'
        + (waiting ? ' ' + waitingText(waiting) + ' The next one starts after this.' : '');
    byId('cancel-all-btn').hidden = !waiting;
    byId('cancel-all-btn').textContent = 'Cancel it and clear the queue';
    dialog.returnValue = ''; // Escape leaves the value of the last time
    dialog.showModal();
    return new Promise((resolve) => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue), { once: true });
    });
}

async function cancelTraining() {
    const job = trainingStatus.training;
    const choice = await askWhatToCancel(jobName(job.config || {}), trainingStatus.queue.length);
    if (!choice) return;
    const answer = await api('/api/training/cancel?job_id=' + encodeURIComponent(job.job_id) + '&clear_queue=' + (choice === 'all'), { method: 'POST' });
    if (answer.ok) cancelledJob = job.job_id;
    if (answer.ok) showMessage('The training stops after the current step.' + (choice === 'all' ? ' The queue is empty.' : ''));
    else showMessage('The training was not cancelled. ' + answer.problem, true);
    pollTrainingStatus();
}

async function cancelBenchmark() {
    const { job_id: jobId, model_id: modelId } = trainingStatus.benchmark;
    if (!confirm('Cancel the benchmark of ' + modelId + '?')) return;
    const answer = await api('/api/benchmark/cancel?job_id=' + encodeURIComponent(jobId), { method: 'POST' });
    if (answer.ok) showMessage('The benchmark stops after the current step.');
    else showMessage('The benchmark was not cancelled. ' + answer.problem, true);
}

// ----- Queue -----

let shownQueue = '[]';

function renderQueue(queue) {
    const section = byId('queue-section');
    const text = JSON.stringify(queue);
    if (text === shownQueue) return; // up to 200 entries, and a rebuilt list would lose the focus
    shownQueue = text;
    const list = byId('queue-container');
    const focused = [...list.children].findIndex((item) => item.contains(document.activeElement));
    const scroll = list.scrollTop;
    byId('queue-title').textContent = plural(queue.length, 'waiting job');
    list.replaceChildren(...queue.map((config, i) => {
        const button = el('button', { type: 'button', className: 'wm-btn small', textContent: 'Remove', attr: { 'aria-label': 'Remove job ' + (i + 1) + ', ' + jobName(config) } });
        button.addEventListener('click', () => removeFromQueue(i, config));
        const details = plural((config.seeds || []).length, 'seed') + ' (' + (config.seeds || []).join(', ') + '), '
            + plural(config.epochs, 'epoch') + (config.auto_benchmark ? ', then benchmark' : '');
        return el('li', {}, el('div', {}, el('b', { textContent: jobName(config) }), el('p', { className: 'wm-muted', textContent: details })), button);
    }));
    section.hidden = queue.length === 0;
    list.scrollTop = scroll;
    if (focused >= 0) {
        const buttons = list.querySelectorAll('button');
        (buttons[Math.min(focused, buttons.length - 1)] || byId('start-training-btn')).focus();
    }
}

/** The server knows jobs only by position, and the queue may have moved on since it was shown: look again first. */
async function removeFromQueue(index, config) {
    if (!confirm('Remove ' + jobName(config) + ' from the queue?')) return;
    const wanted = JSON.stringify(config);
    const status = await api('/api/training/status');
    let position = -1;
    if (status.ok) {
        // Equal jobs are interchangeable. The queue only moves forward, so the job is at its old place or before it
        for (let i = Math.min(index, status.data.queue.length - 1); i >= 0 && position < 0; i--) {
            if (JSON.stringify(status.data.queue[i]) === wanted) position = i;
        }
    }
    if (position < 0) {
        showMessage(status.ok ? 'This job is no longer waiting.' : 'The job was not removed. ' + status.problem, true);
    } else {
        const answer = await api('/api/training/queue/' + position, { method: 'DELETE' });
        if (answer.ok) showMessage(jobName(config) + ' was removed from the queue.');
        else showMessage('The job was not removed. ' + answer.problem, true);
    }
    pollTrainingStatus();
}

async function clearQueue() {
    const count = trainingStatus.queue.length;
    if (!confirm('Remove all ' + plural(count, 'waiting job') + ' from the queue?\n\nThe running training goes on.')) return;
    const answer = await api('/api/training/queue', { method: 'DELETE' });
    if (answer.ok) showMessage('The queue is empty.');
    else showMessage('The queue was not cleared. ' + answer.problem, true);
    byId('start-training-btn').focus(); // the button of the empty queue disappears
    pollTrainingStatus();
}

// ============================================================================
// Models
// ============================================================================

let allModels = null; // { digits: [], arrows: [] }
let activeModels = {}; // what reads now; the config can name another model
let configuredModels = {};
let readers = {};
const NEEDLES = { opencv: 'needle colour', calibrated: 'calibrated needle' }; // names as on the ROI page
const needleOf = (type) => (type === 'arrows' && NEEDLES[readers.arrows?.method]) || '';
let showAll = false;
let sortColumn = 'accuracy';
let sortAsc = false;
try {
    sortColumn = localStorage.getItem('modelSortCol') || 'accuracy';
    sortAsc = localStorage.getItem('modelSortAsc') === 'true';
} catch (error) {} // storage switched off in the browser

const accuracyOf = (model) => model.benchmark?.accuracy ?? model.benchmark?.within_half_pct;
const byText = (read) => (a, b) => (read(a) || '').localeCompare(read(b) || '');
const byNumber = (read, missing) => (a, b) => (read(a) ?? missing) - (read(b) ?? missing);
const createdAt = (model) => model.created_at_zoned || model.created_at || '';

const MODEL_COLUMNS = [
    { key: 'name', label: 'Name', compare: byText((m) => m.id), text: true },
    { key: 'type', label: 'Reads', compare: byText((m) => m.model_type), text: true },
    { key: 'arch', label: 'Architecture', compare: byText((m) => m.architecture), text: true },
    { key: 'res', label: 'Pixels', compare: byNumber((m) => m.resolution, 0) },
    { key: 'samples', label: 'Images', compare: byNumber((m) => m.training_samples, 0) },
    { key: 'accuracy', label: 'Accuracy', compare: byNumber(accuracyOf, -1) },
    { key: 'inftime', label: 'Speed', compare: byNumber((m) => m.benchmark?.inference_time_ms, 9999) },
    { key: 'created', label: 'Created', compare: (a, b) => (Date.parse(createdAt(a)) || 0) - (Date.parse(createdAt(b)) || 0) },
];

async function loadModels() {
    const answer = await api('/api/models');
    if (answer.ok) {
        allModels = answer.data.models;
        activeModels = answer.data.active_models || {};
        configuredModels = answer.data.configured_models || {};
        readers = answer.data.readers || {};
        renderModels();
    } else {
        allModels = null;
        byId('show-all-models').hidden = true;
        byId('models-container').replaceChildren(el('p', { textContent: 'The models could not be loaded. ' + answer.problem + ' Reload the page to try again.' }));
    }
}

function sortModels(column) {
    sortAsc = sortColumn === column.key ? !sortAsc : Boolean(column.text);
    sortColumn = column.key;
    try {
        localStorage.setItem('modelSortCol', sortColumn);
        localStorage.setItem('modelSortAsc', sortAsc);
    } catch (error) {} // the order holds for this page
    renderModels();
}

/** The models to show: failed ones last, archived ones before them, the rest in the chosen order. */
function sortedModels(filter) {
    const column = MODEL_COLUMNS.find(({ key }) => key === sortColumn) || MODEL_COLUMNS[MODEL_COLUMNS.length - 1];
    const rank = (model) => ({ failed: 2, archived: 1 }[model.status] || 0);
    return ['digits', 'arrows'].filter((type) => filter === 'all' || filter === type)
        .flatMap((type) => (allModels[type] || []).map((model) => ({ ...model, model_type: type })))
        .sort((a, b) => rank(a) - rank(b) || column.compare(a, b) * (sortAsc ? 1 : -1));
}

function headerCell(column) {
    const sorted = sortColumn === column.key;
    const button = el('button', { type: 'button', className: 'tab', textContent: column.label, data: { focus: 'sort ' + column.key } });
    if (sorted) button.append(el('span', { textContent: sortAsc ? ' \u25b2' : ' \u25bc', attr: { 'aria-hidden': 'true' } }));
    button.addEventListener('click', () => sortModels(column));
    return el('th', { scope: 'col', attr: sorted ? { 'aria-sort': sortAsc ? 'ascending' : 'descending' } : {} }, button);
}

const muted = (text) => (text ? el('span', { className: 'wm-muted', textContent: text }) : '');

function modelCells(model) {
    const { benchmark } = model;
    const labelled = labelledImages[model.model_type];
    const created = createdAt(model);
    const accuracy = accuracyOf(model);
    const mean = benchmark && benchmark.mae !== undefined ? 'MAE ' + benchmark.mae
        + (benchmark.error_std !== undefined ? ', \u03c3 ' + benchmark.error_std : '')
        + (benchmark.rmse !== undefined ? ', RMSE ' + benchmark.rmse : '') : '';
    const state = model.status === 'failed' ? 'Training failed' + (model.error ? ': ' + model.error : '')
        : model.status === 'damaged' ? 'The file metadata.json is damaged. Restore it, or delete the model.'
            : model.status === 'archived' ? 'Archived' : '';
    return [
        [el('b', { textContent: model.id }), muted(model.seed === undefined || model.seed === null ? '' : 'Seed ' + model.seed),
            muted(model.start_model ? 'Start model, only for collecting images' : ''),
            muted(isSelected(model) && !isActive(model) ? 'Selected, not in use' : ''),
            state && el('span', { textContent: state })],
        [{ digits: 'Digits', arrows: 'Dials' }[model.model_type]],
        [model.architecture_display || prettifyModelName(model.architecture) || 'unknown', muted(model.architecture)],
        [String(model.resolution || 'unknown')],
        [String(model.training_samples || 'unknown'), muted(model.training_samples && labelled
            ? Math.round(model.training_samples / labelled * 100) + ' % of data now' : '')],
        [accuracy === undefined ? 'not tested' : accuracy + ' %', muted(mean)],
        [benchmark && benchmark.inference_time_ms !== undefined ? benchmark.inference_time_ms + ' ms' : 'not tested'],
        [created ? el('time', { dateTime: created, textContent: wmTime.format(created) || created.slice(0, 16).replace('T', ' ') }) : 'unknown'],
    ];
}

const isActive = (model) => activeModels[model.model_type] === model.id;
const isSelected = (model) => configuredModels[model.model_type] === model.id;

function modelButtons(model) {
    const active = isActive(model);
    const selected = isSelected(model);
    const needle = needleOf(model.model_type);
    const button = (label, action, disabled) => {
        const element = el('button', {
            type: 'button', className: 'wm-btn small', textContent: label, disabled: Boolean(disabled),
            data: { focus: action.name + ' ' + model.model_type + ' ' + model.id },
            attr: { 'aria-label': label + ' ' + model.id },
        });
        element.addEventListener('click', () => action(model));
        return element;
    };
    if (['failed', 'damaged'].includes(model.status)) return [button('Log', viewModelLog), button('Delete', deleteModel, active || selected)];
    const benchmark = button('Benchmark', startBenchmark, byId('benchmark-all-btn').disabled);
    benchmark.classList.add('benchmark-btn');
    return [
        // A selected model that was refused can be activated again after it was repaired
        button(active ? 'Active' : !needle ? 'Activate' : selected ? 'Selected' : 'Select', activateModel, active || (needle && selected)),
        benchmark,
        button('Log', viewModelLog),
        button(model.status === 'archived' ? 'Archived' : 'Archive', archiveModel, model.status === 'archived'),
        button('Delete', deleteModel, active || selected),
    ];
}

function modelRow(model) {
    return el('tr', {}, ...modelCells(model).map((content, i) => (
        el('td', { className: MODEL_COLUMNS[i].text ? '' : 'wm-num', data: { label: MODEL_COLUMNS[i].label } }, el('div', {}, ...content))
    )), el('td', {}, el('div', { className: 'actions' }, ...modelButtons(model))));
}

/** Why the model in the config does not read, or ''. */
function selectedProblem(type, name) {
    const [active, selected] = [activeModels[type], configuredModels[type]];
    if (!selected || selected === active || needleOf(type)) return '';
    if (active) return selected + ' is selected and is used after a restart.';
    const problem = readers[type]?.problem;
    return 'No model reads the ' + name + '. ' + (problem ? problem[0].toUpperCase() + problem.slice(1) + '.'
        : selected + ' is selected, but its file is missing or was not loaded.');
}

function renderModels() {
    if (!allModels) return;
    const types = [['digits', 'digits'], ['arrows', 'dials']];
    const named = types.map(([type, name]) => [name, activeModels[type] || needleOf(type)]).filter(([, reader]) => reader);
    const problems = types.map(([type, name]) => selectedProblem(type, name)).filter(Boolean);
    const active = named.length ? 'Active: ' + named.map((pair) => pair.join(' ')).join(', ') : 'No model is active.';
    byId('active-models').textContent = [active + (named.length && problems.length ? '.' : ''), ...problems].join(' ');
    byId('needle-hint').hidden = !needleOf('arrows');
    const container = byId('models-container');
    const models = sortedModels(document.querySelector('input[name="model-filter"]:checked').value);
    const shown = showAll ? models : models.slice(0, MODELS_SHOWN);
    const hadFocus = container.contains(document.activeElement);
    const focusKey = hadFocus ? document.activeElement.dataset.focus : null;
    if (models.length) {
        container.replaceChildren(el('table', { className: 'models' },
            el('thead', {}, el('tr', {}, ...MODEL_COLUMNS.map(headerCell), el('th', { scope: 'col', textContent: 'Actions' }))),
            el('tbody', {}, ...shown.map(modelRow))));
    } else {
        container.replaceChildren(el('p', { textContent: 'No models yet. Train one above.' }));
    }
    byId('show-all-models').hidden = shown.length === models.length;
    byId('show-all-models').textContent = 'Show all ' + models.length + ' models';
    if (hadFocus) {
        const same = [...container.querySelectorAll('[data-focus]')].find((element) => element.dataset.focus === focusKey);
        (same && !same.disabled ? same : byId('models-title')).focus();
    }
}

const modelUrl = (model) => '/api/models/' + encodeURIComponent(model.model_type) + '/' + encodeURIComponent(model.id);

/** Changes a model and reloads the list, or says why it did not work. */
async function changeModel(model, url, method, done, failed) {
    const answer = await api(url, { method });
    if (answer.ok) showMessage(model.id + ' ' + done + '.');
    else showMessage(model.id + ' ' + failed + '. ' + answer.problem, true);
    if (answer.ok) await loadModels();
}

async function activateModel(model) {
    const answer = await api(modelUrl(model) + '/activate', { method: 'POST' });
    if (!answer.ok) return showMessage(model.id + ' was not activated. ' + answer.problem, true);
    await loadModels();
    if (answer.data.in_use) showMessage(model.id + ' is active now.');
    else showMessage(answer.data.message, !needleOf(model.model_type));
}

function archiveModel(model) {
    if (!confirm('Archive the model ' + model.id + '?\n\nIt moves to the end of the list. Its files stay.')) return null;
    return changeModel(model, modelUrl(model) + '/archive', 'POST', 'is archived', 'was not archived');
}

function deleteModel(model) {
    const what = model.status === 'failed' ? 'the failed training ' + model.id + ' and its log' : 'the model ' + model.id;
    if (!confirm('Delete ' + what + '?\n\nThis cannot be undone.')) return null;
    return changeModel(model, modelUrl(model), 'DELETE', 'is deleted', 'was not deleted');
}

async function startBenchmark(model) {
    const answer = await api(modelUrl(model) + '/benchmark', { method: 'POST' });
    if (answer.ok) showMessage('The benchmark of ' + model.id + ' has started.');
    else showMessage('The benchmark was not started. ' + answer.problem, true);
    pollTrainingStatus();
}

async function startBenchmarkAll() {
    const answer = await api('/api/models/benchmark-all', { method: 'POST' });
    if (answer.ok) showMessage('The benchmark of all models has started.');
    else showMessage('The benchmark was not started. ' + answer.problem, true);
    pollTrainingStatus();
}

// ----- Log of one model -----

async function openLog(title, url) {
    const dialog = byId('log-dialog');
    const text = byId('log-dialog-text');
    byId('log-dialog-title').textContent = title;
    text.textContent = 'Loading the log';
    text.dataset.url = url;
    const opener = document.activeElement;
    dialog.showModal();
    dialog.addEventListener('close', () => {
        // The list may have been rebuilt meanwhile
        const same = [...document.querySelectorAll('[data-focus]')].find((element) => element.dataset.focus === opener.dataset.focus);
        (opener.isConnected ? opener : same || byId('models-title')).focus();
    }, { once: true });
    const answer = await api(url);
    if (text.dataset.url !== url) return; // another log was opened
    if (answer.ok && answer.data.logs.length) text.textContent = answer.data.logs.join('\n');
    else text.textContent = answer.ok || answer.status === 404 ? 'There is no log for this training.' : 'The log could not be loaded. ' + answer.problem;
    text.scrollTop = text.scrollHeight;
}

function viewModelLog(model) {
    return openLog('Log of ' + model.id, modelUrl(model) + '/logs');
}

// ============================================================================
// Start
// ============================================================================

function init() {
    byId('dedup-btn').addEventListener('click', deleteDuplicates);
    byId('upload-form').addEventListener('submit', uploadTrainingData);
    byId('labelling-start-btn').addEventListener('click', startLabelling);
    byId('labelling-stop-btn').addEventListener('click', stopLabelling);
    byId('labelling-delete-btn').addEventListener('click', deleteLabelling);
    byId('synthetic-form').addEventListener('submit', startGeneration);
    byId('synth-delete-btn').addEventListener('click', deleteGenerated);

    suggestionsLoaded = loadSuggestions();
    initCombobox(byId('arch-search'), byId('arch-list'), byId('arch-status'), {
        onPick: (value) => { architecture = value; },
        restingText: () => prettifyModelName(architecture),
    });
    initCombobox(byId('matrix-arch-search'), byId('matrix-arch-list'), byId('matrix-arch-status'), { onPick: addArchitecture, restingText: () => '' });
    byId('arch-search').value = prettifyModelName(architecture); // a reload may have kept another text
    byId('matrix-groups').addEventListener('click', (evt) => {
        const { group } = evt.target.dataset;
        if (!group) return;
        (suggested || []).filter((entry) => group === 'all' || entry.group === group)
            .forEach(({ name }) => addArchitecture(name, prettifyModelName(name)));
    });
    byId('training-form').addEventListener('submit', startTraining);
    byId('training-form').addEventListener('change', updateForm);
    byId('seeds').addEventListener('input', updateForm);

    byId('cancel-training-btn').addEventListener('click', cancelTraining);
    byId('cancel-benchmark-btn').addEventListener('click', cancelBenchmark);
    byId('clear-queue-btn').addEventListener('click', clearQueue);
    byId('benchmark-all-btn').addEventListener('click', startBenchmarkAll);
    byId('model-filter').addEventListener('change', renderModels);
    byId('show-all-models').addEventListener('click', () => {
        const first = MODELS_SHOWN;
        showAll = true;
        renderModels();
        const row = document.querySelectorAll('#models-container tbody tr')[first];
        if (row) row.querySelector('button:not(:disabled)').focus(); // the pressed button is gone
    });
    byId('log-dialog-close').addEventListener('click', () => byId('log-dialog').close());

    renderState();
    updateForm();
    loadTrainingStats();
    loadModels();
    pollTrainingStatus();
    followGeneration(false);
    followLabelling(false);
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) clearTimeout(pollTimer);
        else pollTrainingStatus();
    });
}

document.addEventListener('DOMContentLoaded', init);
