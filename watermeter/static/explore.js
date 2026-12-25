/*
 * Explore page: labelled images per class, and the searches for wrong labels and near-duplicates.
 * Helpers are in training-common.js.
 */
'use strict';

const IMAGES_PER_LOAD = 50;

let currentClass = null;
let imageTotal = 0;
let imageRun = 0; // answers for a class that is no longer shown are ignored

const currentType = () => document.querySelector('input[name="explore-type"]:checked').value;
const className = (type, name) => (type === 'digits' ? 'Digit ' : 'Dial value ') + name;

/** A checkbox with an image. The whole tile is its label. */
function imageTile(source, value, name, checked, ...lines) {
    return el('label', { className: 'tile' },
        el('input', { type: 'checkbox', value, checked, attr: { 'aria-label': [name, ...lines].join(', ') } }),
        el('img', { src: source, alt: '', title: name, loading: 'lazy' }),
        ...lines.map((line) => el('span', { textContent: line })));
}

const boxes = (id) => [...document.querySelectorAll('#' + id + ' input')];
const chosen = (id) => boxes(id).filter((box) => box.checked).map((box) => box.value);

function selectAll(id, checked) {
    boxes(id).forEach((box) => { box.checked = checked; });
    updateButtons();
}

/** The buttons say how many images they act on. */
function updateButtons() {
    const label = (id, text, count) => {
        byId(id).textContent = count ? text + ' (' + count + ')' : text;
        byId(id).disabled = count === 0;
    };
    const count = chosen('image-grid').length;
    label('btn-bulk-move', 'Send to labelling', count);
    label('btn-bulk-delete', 'Delete', count);
    label('mislabel-confirm-btn', 'Send to labelling', chosen('mislabel-grid').length);
}

// ----- Classes -----

async function loadClasses() {
    const type = currentType();
    const answer = await api('/api/training-data/stats');
    if (type !== currentType()) return;
    const list = byId('class-list');
    if (!answer.ok) {
        list.replaceChildren();
        byId('class-message').textContent = 'The images could not be counted. ' + answer.problem + ' Reload the page to try again.';
        byId('class-message').hidden = false;
        return;
    }
    const counts = answer.data.ground_truth[type] || {};
    const names = type === 'digits' ? [...DIGITS, 'NAN'] : Object.keys(counts).sort((a, b) => parseFloat(a) - parseFloat(b));
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.name : null;
    list.replaceChildren(...names.map((name) => {
        const button = el('button', { type: 'button', className: 'wm-btn small', data: { name }, attr: { 'aria-pressed': String(name === currentClass) } },
            el('span', { textContent: name }), ' ',
            el('span', { className: 'wm-num', textContent: counts[name] || 0 }), el('span', { className: 'visually-hidden', textContent: ' images' }));
        button.addEventListener('click', () => showClass(name));
        return button;
    }));
    byId('class-message').hidden = names.length > 0;
    byId('class-message').textContent = 'No labelled images of dials yet.';
    const same = [...list.children].find((button) => button.dataset.name === focused);
    if (same) same.focus();
}

function showClass(name) {
    currentClass = name;
    [...byId('class-list').children].forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.name === name)));
    byId('image-panel').hidden = name === null;
    byId('image-grid').replaceChildren();
    byId('load-more').hidden = true;
    updateButtons();
    if (name === null) return;
    byId('image-panel-title').textContent = className(currentType(), name);
    byId('image-panel-page').textContent = 'Loading the images';
    loadImages();
}

function changeType() {
    imageRun += 1;
    showClass(null);
    loadClasses();
}

// ----- Images of a class -----

function showImageCount() {
    const shown = boxes('image-grid').length;
    byId('image-panel-page').textContent = imageTotal ? shown + ' of ' + plural(imageTotal, 'image') + ' shown' : 'There are no images in this class.';
    byId('load-more').hidden = shown >= imageTotal;
}

async function loadImages() {
    const run = ++imageRun;
    const type = currentType();
    const name = currentClass;
    const grid = byId('image-grid');
    // Not a page number: moved and deleted images are gone from the list of the server too
    const offset = grid.children.length;
    const continued = document.activeElement === byId('load-more');
    byId('load-more').disabled = true;
    const answer = await api('/api/training-data/images?type=' + type + '&class_name=' + encodeURIComponent(name)
        + '&offset=' + offset + '&limit=' + IMAGES_PER_LOAD);
    if (run !== imageRun) return;
    byId('load-more').disabled = false;
    if (!answer.ok) {
        byId('image-panel-page').textContent = 'The images could not be loaded. ' + answer.problem;
        byId('load-more').hidden = false;
        return;
    }
    imageTotal = answer.data.total;
    const known = new Set(boxes('image-grid').map((box) => box.value)); // new images may have shifted the list
    const folder = '/api/training-data/image/' + type + '/' + encodeURIComponent(name) + '/';
    const tiles = answer.data.filenames.filter((file) => !known.has(file))
        .map((file) => imageTile(folder + encodeURIComponent(file), file, file, false));
    grid.append(...tiles);
    if (!answer.data.filenames.length) imageTotal = boxes('image-grid').length;
    showImageCount();
    updateButtons();
    if (continued && tiles.length) tiles[0].querySelector('input').focus();
}

/** Moves or deletes the chosen images, then shows what is left. */
async function changeChosen(button, busy, url, countField, done, failed) {
    const type = currentType();
    const name = currentClass;
    const files = chosen('image-grid');
    button.disabled = true;
    button.textContent = busy;
    const answer = await postJson(url, { type, class_name: name, filenames: files });
    if (answer.ok) {
        const { error_count: errors, errors: reasons } = answer.data;
        const text = plural(answer.data[countField], 'image') + ' ' + done + '.';
        showMessage(errors ? text + ' ' + errors + ' failed: ' + reasons[0] : text, Boolean(errors));
    } else {
        showMessage('The images were not ' + failed + '. ' + answer.problem, true);
    }
    if (answer.ok && type === currentType() && name === currentClass) {
        if (answer.data.error_count) {
            showClass(name); // which ones are left is only known to the server
        } else {
            const gone = new Set(files);
            boxes('image-grid').filter((box) => gone.has(box.value)).forEach((box) => box.parentNode.remove());
            imageTotal = Math.max(0, imageTotal - files.length);
            showImageCount();
        }
        byId('image-panel-title').focus(); // the button is disabled now
    }
    updateButtons();
    if (answer.ok) loadClasses();
}

function moveChosen() {
    return changeChosen(byId('btn-bulk-move'), 'Sending', '/api/training-data/bulk-move-to-input', 'moved_count', 'sent to labelling', 'sent');
}

function deleteChosen() {
    const count = chosen('image-grid').length;
    if (!confirm('Delete ' + plural(count, 'image') + ' of ' + className(currentType(), currentClass) + '?\n\nThis cannot be undone.')) return null;
    return changeChosen(byId('btn-bulk-delete'), 'Deleting', '/api/training-data/bulk-delete', 'deleted_count', 'deleted', 'deleted');
}

// ----- Searches. Their results name their type, because the page may show the other one meanwhile -----

let mislabelType = null;
let pruneType = null;
let pruneCount = 0;

/** After a confirmation: the counts and the open class have changed. */
function refreshImages(type) {
    if (type !== currentType()) return;
    loadClasses();
    if (currentClass !== null) showClass(currentClass);
}

/** The server no longer has the result (409): hide it with its button, keep the reason visible. */
function showConfirmProblem(kind, answer) {
    if (answer.status === 409) {
        byId(kind + '-results').hidden = true;
        showStatus(byId(kind + '-status'), 'fault', 'Nothing was changed', answer.problem);
        byId('tools-title').focus();
    } else {
        showMessage('Nothing was changed. ' + answer.problem, true);
    }
}

function findMislabels() {
    const type = currentType();
    return whileBusy(byId('mislabel-scan-btn'), 'Reading the images', async () => {
        const status = byId('mislabel-status');
        byId('mislabel-results').hidden = true;
        showStatus(status, '', 'The model reads all labelled images of ' + TYPE_NAMES[type], 'This can take minutes.');
        const answer = await postJson('/api/training-data/mislabel/scan', { type });
        if (!answer.ok) {
            showStatus(status, 'fault', 'The search for wrong labels failed', answer.problem);
            return;
        }
        const { suspects, total_scanned: scanned } = answer.data;
        showStatus(status, '', 'Wrong labels of ' + TYPE_NAMES[type], suspects.length
            ? 'The model disagrees with the label of ' + suspects.length + ' of ' + plural(scanned, 'image') + '.'
            : 'The model agrees with the labels of all ' + plural(scanned, 'image') + '.');
        if (!suspects.length) return;
        mislabelType = type;
        byId('mislabel-grid').replaceChildren(...suspects.map((s) => imageTile(
            'data:image/jpeg;base64,' + s.image_base64, s.path, s.filename, true,
            'Label ' + s.current_label, 'Model ' + s.predicted_label, (s.confidence * 100).toFixed(1) + ' % sure')));
        byId('mislabel-results').hidden = false;
        updateButtons();
    });
}

async function confirmMislabels() {
    const button = byId('mislabel-confirm-btn');
    button.disabled = true;
    const answer = await postJson('/api/training-data/mislabel/confirm', { type: mislabelType, selected: chosen('mislabel-grid') });
    if (answer.ok) {
        const { moved_count: moved, error_count: errors, errors: reasons } = answer.data;
        byId('mislabel-results').hidden = true;
        showStatus(byId('mislabel-status'), errors ? 'check' : '', plural(moved, 'image') + ' sent to labelling',
            errors ? errors + ' failed: ' + reasons[0] : '');
        byId('tools-title').focus();
        refreshImages(mislabelType);
    } else {
        showConfirmProblem('mislabel', answer);
    }
    button.disabled = false;
}

function findNearDuplicates() {
    const type = currentType();
    return whileBusy(byId('prune-preview-btn'), 'Comparing the images', async () => {
        const status = byId('prune-status');
        byId('prune-results').hidden = true;
        showStatus(status, '', 'Comparing all labelled images of ' + TYPE_NAMES[type]);
        const answer = await postJson('/api/training-data/prune/preview', { type });
        if (!answer.ok) {
            showStatus(status, 'fault', 'The search for near-duplicates failed', answer.problem);
            return;
        }
        const { total_before: before, total_after: after, total_removable: removable, classes } = answer.data;
        if (!removable) {
            showStatus(status, '', 'Near-duplicates of ' + TYPE_NAMES[type], 'There is nothing to delete among the ' + plural(before, 'image') + '.');
            return;
        }
        pruneType = type;
        pruneCount = removable;
        showStatus(status, '', 'Near-duplicates of ' + TYPE_NAMES[type],
            removable + ' of ' + plural(before, 'image') + ' can be deleted, ' + after + ' stay.');
        byId('prune-class-list').replaceChildren(...Object.keys(classes).sort().filter((name) => classes[name].removable).map((name) => (
            el('li', { textContent: className(type, name) + ': ' + classes[name].removable + ' of ' + classes[name].before })
        )));
        byId('prune-confirm-btn').textContent = 'Delete ' + plural(removable, 'near-duplicate');
        byId('prune-results').hidden = false;
    });
}

async function confirmPrune() {
    if (!confirm('Delete ' + plural(pruneCount, 'near-duplicate') + ' of ' + TYPE_NAMES[pruneType] + '?\n\nThis cannot be undone.')) return;
    const button = byId('prune-confirm-btn');
    button.disabled = true;
    const answer = await postJson('/api/training-data/prune/confirm', { type: pruneType });
    if (answer.ok) {
        const errors = answer.data.total_errors;
        byId('prune-results').hidden = true;
        showStatus(byId('prune-status'), errors ? 'check' : '', plural(answer.data.total_deleted, 'near-duplicate') + ' deleted',
            errors ? plural(errors, 'image') + ' could not be deleted. The container log says why.' : '');
        byId('tools-title').focus();
        refreshImages(pruneType);
    } else {
        showConfirmProblem('prune', answer);
    }
    button.disabled = false;
}

function init() {
    byId('explore-type').addEventListener('change', changeType);
    byId('image-grid').addEventListener('change', updateButtons);
    byId('mislabel-grid').addEventListener('change', updateButtons);
    byId('select-all').addEventListener('click', () => selectAll('image-grid', true));
    byId('select-none').addEventListener('click', () => selectAll('image-grid', false));
    byId('mislabel-select-all').addEventListener('click', () => selectAll('mislabel-grid', true));
    byId('mislabel-select-none').addEventListener('click', () => selectAll('mislabel-grid', false));
    byId('btn-bulk-move').addEventListener('click', moveChosen);
    byId('btn-bulk-delete').addEventListener('click', deleteChosen);
    byId('load-more').addEventListener('click', loadImages);
    byId('mislabel-scan-btn').addEventListener('click', findMislabels);
    byId('mislabel-confirm-btn').addEventListener('click', confirmMislabels);
    byId('prune-preview-btn').addEventListener('click', findNearDuplicates);
    byId('prune-confirm-btn').addEventListener('click', confirmPrune);
    loadClasses();
}

document.addEventListener('DOMContentLoaded', init);
