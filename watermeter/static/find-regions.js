// ROI page, step "Find regions": searches the image, shows every box with its name, and saves what was confirmed.
// Until then nothing is saved: the boxes live here and not in `overlays`. Uses the image and the tools of roi-config.js.
window.wmFind = (function () {
    'use strict';

    const $ = (id) => document.getElementById(id);
    const MOST = 6;  // digits or dials, as in the steps
    const KINDS = {
        digits: { letter: 'D', one: 'digit', url: '/api/roi/digit-preview' },
        analogs: { letter: 'A', one: 'dial', url: '/api/roi/analog-preview' },
        markers: { letter: 'M', one: 'marker' },
    };
    const ORDINALS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth'];

    let searching = null;  // the request whose answer is awaited
    let result = null;     // what is being checked, null before the search
    let drawing = null;    // {kind, index} of the box that is drawn now
    let numbering = null;  // dials that already have their new name, in this order
    let selected = null;   // {kind, index} of the box that was chosen in the image

    const ordinal = (i) => ORDINALS[i] || `${i + 1}th`;
    const centre = (box) => ({ x: (box.x + box.width / 2) * canvas.width, y: (box.y + box.height / 2) * canvas.height });
    const isRead = (kind, i) => kind !== 'digits' || (i >= result.digits.first && i <= result.digits.last);

    /** The name that a box has now, or nothing if it is not read. */
    function nameOf(kind, i) {
        if (kind === 'digits') return isRead(kind, i) ? `D${i - result.digits.first + 1}` : '';
        if (kind === 'analogs' && numbering) return numbering.includes(i) ? `A${numbering.indexOf(i) + 1}` : '';
        return `${KINDS[kind].letter}${i + 1}`;
    }

    /** The boxes that would be saved, or null if this kind stays as it is. */
    function chosen(kind) {
        const { boxes, keep, first, last } = result[kind];
        if (keep || !boxes.some(Boolean)) return null;
        if (kind === 'digits') return boxes.slice(first, last + 1);
        return kind === 'markers' && !boxes.every(Boolean) ? null : boxes;
    }

    // ----- Search -----

    async function search(view) {
        drop();
        const request = searching = {};
        setBusy(true);
        if (result) news('Looking again in the turned image');
        else say('find-message', 'Looking for digits, dials and markers');
        let data;
        try {
            data = await post('/api/roi/find-regions', { rotation: savedRotation || 0, ...(view ? { view } : {}) });
        } catch (error) {
            data = { success: false, message: `Nothing was searched. ${error.message}` };
        }
        if (request !== searching) return;  // the step was closed, or there is a new image
        searching = null;
        setBusy(false);
        say('find-message', '');
        if (!data.success) {
            news('');
            if (result) showSave();
            say(result ? 'find-save-message' : 'find-message', data.message, true);
            (result ? $('find-turn-180-btn') : $('find-btn')).focus({ preventScroll: true });  // a disabled button loses it
            return;
        }
        take(data);
        await showCorrected(data.view);
    }

    async function post(url, body) {
        const response = await fetch(url, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        return response.json();
    }

    function setBusy(busy) {
        ['find-btn', 'find-hand-btn', 'find-turn-180-btn', 'find-turn-36-btn', 'find-save-btn'].forEach((id) => { $(id).disabled = busy; });
        $('find-btn').textContent = busy ? 'Looking' : 'Find regions';
    }

    function take(data) {
        const earlier = result;
        const kinds = {};
        Object.keys(KINDS).forEach((kind) => {
            const { found, saved: mine, keep, text, first, last } = data.regions[kind];
            kinds[kind] = { boxes: found.map(fromSaved), mine, keep, text, first, last };
        });
        while (kinds.markers.boxes.length < 2) kinds.markers.boxes.push(null);
        numbering = selected = null;
        result = { ...kinds, mark: data.mark, view: data.view, shown: new Set(),
            sure: data.direction_sure === null ? !earlier || earlier.sure : data.direction_sure };
        say('find-summary', data.message);
        say('find-news', '');
        say('find-save-message', '');
        $('find-start').hidden = true;
        $('find-review').hidden = false;
        show();
        $('find-summary').focus({ preventScroll: true });
        ['digits', 'analogs'].forEach((kind) => result[kind].boxes.forEach((box) => read(kind, box)));
    }

    /** The image with the correction that was found. Without one, the image on the page is the right one. */
    async function showCorrected(view) {
        if (!view) return;
        const mine = result;
        try {
            const data = await post('/api/roi/correction-preview', view);
            if (!data.success) throw new Error(data.message);
            const corrected = new Image();
            corrected.onload = () => {
                if (result !== mine) return;
                pendingImage = null;  // an earlier load must not replace this one
                image = corrected;
                showImage();
                show();
            };
            corrected.src = data.image;
        } catch (error) {
            if (result === mine) say('find-save-message', `The image cannot be shown. ${error.message}`, true);
        }
    }

    function read(kind, box) {
        const mine = result;
        const extra = mine.view ? { view: mine.view } : {};
        return readRegion([box], 0, KINDS[kind].url, () => { if (result === mine) showBox(kind, box); }, extra);
    }

    /** Forget a search that is under way. */
    function drop() {
        searching = null;
        setBusy(false);
        setOverlayMode(null);
    }

    /** Back to the start of the step, without the result. */
    function forget() {
        drop();
        const had = result;
        result = numbering = selected = null;
        $('find-start').hidden = false;
        $('find-review').hidden = true;
        say('find-message', '');
        if (had) loadImage();  // as it is saved
        return !!had;
    }

    // ----- What the owner says about the boxes -----

    const ACTIONS = {
        start(kind, i) {
            const digits = result.digits;
            digits.first = i;
            if (digits.last < i) digits.last = digits.boxes.length - 1;
            digits.last = Math.min(digits.last, i + MOST - 1);
            news(`D1 is now the ${ordinal(i)} digit. ${number(digits.last - i + 1, 'digit')} will be read.`);
        },
        end(kind, i) {
            const digits = result.digits;
            digits.last = i;
            if (digits.first > i) digits.first = 0;
            digits.first = Math.max(digits.first, i - MOST + 1);
            news(`The last digit is now the ${ordinal(i)} one. ${number(i - digits.first + 1, 'digit')} will be read.`);
        },
        first(kind, i) {
            const { boxes } = result.analogs;
            result.analogs.boxes = [...boxes.slice(i), ...boxes.slice(0, i)];
            news(`A1 is now the dial that was A${i + 1}. The others follow in their order.`);
            return 0;
        },
        pick(kind, i) {
            const { boxes } = result.analogs;
            if (numbering.includes(i)) return i;
            numbering.push(i);
            if (numbering.length === boxes.length - 1) numbering.push(boxes.findIndex((_, other) => !numbering.includes(other)));
            if (numbering.length < boxes.length) {
                news(`This is A${numbering.length}. Now select A${numbering.length + 1}.`);
                return i;
            }
            result.analogs.boxes = numbering.map((old) => boxes[old]);
            const place = numbering.indexOf(i);
            numbering = null;
            news('All dials are numbered.');
            return place;
        },
        remove(kind, i) {
            const list = result[kind];
            list.boxes.splice(i, 1);
            if (kind === 'digits') {
                if (i < list.first) list.first -= 1;
                if (i <= list.last) list.last -= 1;
                if (list.last < list.first) Object.assign(list, { first: 0, last: list.boxes.length - 1 });
                list.first = Math.max(list.first, list.last - MOST + 1);
            }
            news(`Removed. ${number(list.boxes.length, KINDS[kind].one)} left.`);
            return Math.min(i, list.boxes.length - 1);
        },
    };

    const number = (count, one) => `${count} ${one}${count === 1 ? '' : 's'}`;

    function startNumbering() {
        numbering = numbering ? null : [];
        news(numbering ? 'Select A1, in the image or in the list.' : 'The names stay as they were.');
        show();
    }

    /** One more wheel beside the row, with its size and distance. */
    function addDigit(right) {
        const { boxes } = result.digits;
        const edge = right ? boxes[boxes.length - 1] : boxes[0];
        const other = right ? boxes[0] : boxes[boxes.length - 1];
        const steps = boxes.length - 1;
        const way = steps ? { x: (edge.x - other.x) / steps, y: (edge.y - other.y) / steps }
            : { x: (right ? 1.5 : -1.5) * edge.width, y: 0 };
        const box = { x: roundShare(edge.x + way.x), y: roundShare(edge.y + way.y), width: edge.width, height: edge.height };
        if (box.x < 0 || box.y < 0 || box.x + box.width > 1 || box.y + box.height > 1) {
            news('There is no room for another digit in the image.');
            return;
        }
        insert('digits', box);
    }

    /** Put a new box where it belongs: digits from left to right, dials clockwise. */
    function insert(kind, bare, index) {
        const list = result[kind];
        const box = fromSaved(bare);
        list.keep = false;
        if (kind === 'markers') {
            list.boxes[index] = box;
            news(`M${index + 1} is drawn.`);
        } else if (kind === 'digits') {
            const place = list.boxes.filter((other) => other.x < box.x).length;
            const behind = place > list.last;
            list.boxes.splice(place, 0, box);
            list.first = Math.min(list.first, place);
            list.last = behind ? place : list.last + 1;
            if (behind) list.first = Math.max(list.first, place - MOST + 1);
            else list.last = Math.min(list.last, list.first + MOST - 1);
            news(`Added. This is the ${ordinal(place)} digit.`);
        } else {
            const place = placeOfDial(box);
            list.boxes.splice(place, 0, box);
            news(`Added as A${place + 1}. Check the names.`);
        }
        show();
        if (KINDS[kind].url) read(kind, box);
    }

    function placeOfDial(box) {
        const points = [...result.analogs.boxes, box].map(centre);
        const middle = { x: 0, y: 0 };
        points.forEach((point) => { middle.x += point.x / points.length; middle.y += point.y / points.length; });
        const angles = points.map((point) => Math.atan2(point.y - middle.y, point.x - middle.x));
        const behindFirst = angles.map((angle) => (angle - angles[0] + 4 * Math.PI) % (2 * Math.PI));
        const own = behindFirst.pop();
        return points.length < 3 ? points.length - 1 : behindFirst.filter((angle) => angle < own).length;
    }

    function draw(kind, index) {
        if (drawing && drawing.kind === kind && drawing.index === index) {
            setOverlayMode(null);
            return;
        }
        setOverlayMode(null);
        startDrawing('find_select', kind === 'markers' ? `M${index + 1}` : `a ${KINDS[kind].one}`);
        drawing = { kind, index };
        showPressed();
    }

    function drawn(box) {
        const { kind, index } = drawing;
        setOverlayMode(null);
        insert(kind, box, index);
    }

    function modeChanged(mode) {
        if (mode === 'find_select' || !drawing) return;
        drawing = null;
        showPressed();
    }

    /** A click in the image: names a dial while they are numbered, otherwise shows the box in the list. */
    function clicked(point) {
        for (const kind of ['digits', 'analogs']) {
            if (result[kind].keep) continue;
            const i = result[kind].boxes.findIndex((box) => point.x >= box.x && point.x <= box.x + box.width &&
                point.y >= box.y && point.y <= box.y + box.height);
            if (i === -1 || (numbering && kind === 'digits')) continue;
            act(numbering ? 'pick' : '', kind, i);
            return;
        }
    }

    /** Do something with a box, show it, and keep the focus at this box. */
    function act(action, kind, i, button) {
        const place = (action ? ACTIONS[action](kind, i) : i) ?? i;
        selected = { kind, index: place };
        show();
        const row = $(`find-${kind}-list`).children[place];
        const same = button && row && [...row.querySelectorAll('button')].find((other) => other.dataset.act === action);
        (same || row || $(`find-${kind}-title`)).focus();
    }

    // ----- Show -----

    const say = showStepMessage;

    function news(text) {
        $('find-news').textContent = text;
    }

    function show() {
        if (!result) return;
        Object.keys(KINDS).forEach(showKind);
        $('find-turn-180-btn').hidden = !result.view;
        $('find-turn-36-btn').hidden = !result.view || result.sure;
        showSave();
        render();
    }

    function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function rowButton(text, about, action) {
        const button = element('button', 'wm-btn small', text);
        button.type = 'button';
        button.dataset.act = action;
        button.setAttribute('aria-label', `${text}, ${about}`);
        return button;
    }

    function showKind(kind) {
        const list = result[kind];
        const some = list.boxes.some(Boolean);
        $(`find-${kind}-text`).textContent = list.text;
        $(`find-${kind}-choice`).hidden = !(some && list.mine.length);
        $(`find-${kind}-mine`).checked = list.keep;
        $(`find-${kind}-found`).checked = !list.keep;
        const hidden = list.keep && some;
        $(`find-${kind}-list`).hidden = hidden;
        $(`find-${kind}-actions`).hidden = hidden;
        const rows = list.boxes.flatMap((box, i) => (box ? [row(kind, box, i)] : []));
        $(`find-${kind}-list`).replaceChildren(...(hidden ? [] : rows));
        if (kind === 'digits') {
            $('find-add-left-btn').hidden = $('find-add-right-btn').hidden = !some;
        } else if (kind === 'analogs') {
            $('find-analogs-help').hidden = !some || hidden;
            $('find-number-btn').hidden = list.boxes.length < 2;
            $('find-number-btn').textContent = numbering ? 'Stop numbering' : 'Number them myself';
            $('find-draw-analogs-btn').hidden = list.boxes.length >= MOST || !!numbering;
        }
        showPressed();
        result.shown.add(kind);
    }

    function row(kind, box, i) {
        const { one } = KINDS[kind];
        const about = `${ordinal(i)} ${one}`;
        const item = element('li', isRead(kind, i) ? 'find-row' : 'find-row unread');
        item.tabIndex = -1;
        const preview = element('div', 'region-preview');
        const words = element('p');
        words.append(element('b', '', nameOf(kind, i) || (kind === 'digits' ? 'Not read' : '?')));
        if (kind !== 'markers' && nameOf(kind, i)) {
            const place = kind === 'digits' ? String(10 ** (result.digits.last - i)) : `0.${'0'.repeat(Number(nameOf(kind, i).slice(1)) - 1)}1`;
            words.append(' ', element('span', 'wm-muted', `×${place}`));
        }
        if (kind !== 'markers') words.append(element('span', 'find-value'));
        const actions = element('div', 'step-actions');
        if (kind === 'digits') {
            if (i !== result.digits.first) actions.append(rowButton('Start here', about, 'start'));
            if (i !== result.digits.last) actions.append(rowButton('End here', about, 'end'));
        }
        if (kind === 'analogs' && numbering && !numbering.includes(i)) {
            actions.append(rowButton(`This is A${numbering.length + 1}`, about, 'pick'));
        }
        if (kind === 'analogs' && !numbering && i) actions.append(rowButton('This is A1', about, 'first'));
        if (kind !== 'markers' && !numbering) actions.append(rowButton('Remove', about, 'remove'));
        item.append(preview, words, actions);
        fill(item, kind, box, i);
        return item;
    }

    /** Picture and value of a box in its row. */
    function fill(item, kind, box, i) {
        const source = box.image || (imageLoaded ? cropFromCanvas(box) : null);
        if (source) item.children[0].replaceChildren(cropImage(source, `Image of the ${ordinal(i)} ${KINDS[kind].one}`));
        if (kind !== 'markers') item.children[1].children[item.children[1].children.length - 1].textContent = regionText(box);
    }

    function showBox(kind, box) {
        const i = result[kind].boxes.indexOf(box);
        const item = $(`find-${kind}-list`).children[i];
        if (i !== -1 && item) fill(item, kind, box, i);
    }

    function showPressed() {
        [['find-draw-digits-btn', 'digits', 0], ['find-draw-analogs-btn', 'analogs', 0], ['find-draw-m1-btn', 'markers', 0],
            ['find-draw-m2-btn', 'markers', 1]].forEach(([id, kind, index]) => {
            $(id).setAttribute('aria-pressed', String(!!drawing && drawing.kind === kind && drawing.index === index));
        });
    }

    /** Small differences of a new calculation are no reason to change a correction whose regions all fit. */
    function viewChanged() {
        if (!result.view) return false;
        if (savedRotation === null) return true;
        if (Object.keys(KINDS).some((kind) => chosen(kind))) return true;  // these boxes belong to this correction
        const turned = Math.abs(result.view.rotation - savedRotation) % 360;
        return Math.min(turned, 360 - turned) > 0.5 || Math.abs(result.view.fisheye_correction - (savedFisheye || 0)) > 0.03 ||
            Math.abs(result.view.tilt_x - savedTilt[0]) > 1 || Math.abs(result.view.tilt_y - savedTilt[1]) > 1;
    }

    function showSave() {
        const button = $('find-save-btn');
        const parts = Object.keys(KINDS).filter((kind) => chosen(kind));
        const open = (savedRotation === null && !result.view) || Object.keys(KINDS).some((kind) => !saved[kind] && !chosen(kind));
        const nothing = !parts.length && !viewChanged();
        const tooMany = !result.analogs.keep && result.analogs.boxes.length > MOST;
        button.textContent = open ? 'Save these' : 'Save all';
        button.disabled = nothing || tooMany || !!numbering;
        const why = tooMany ? `${MOST} dials at most. Remove what is not a dial.` : numbering ? 'Number all dials first.' :
            nothing ? 'Nothing has changed, so there is nothing to save.' : '';
        $('find-why').textContent = why;
        const again = saved.analogs && arrowsMode === 'calibrated' && (parts.includes('analogs') || viewChanged());
        $('find-calibrate').hidden = !again;
    }

    /** The boxes in the image; called by render(). */
    function paint() {
        Object.keys(KINDS).forEach((kind) => {
            const { boxes, mine, keep } = result[kind];
            mine.forEach((box, i) => drawBox(box, keep ? `${KINDS[kind].letter}${i + 1}` : '', false, false, !keep));
            if (keep) return;
            boxes.forEach((box, i) => {
                if (!box) return;
                const marked = !!selected && selected.kind === kind && selected.index === i;
                const name = nameOf(kind, i);
                drawBox(box, name || (kind === 'digits' ? '–' : '?'), marked || (isRead(kind, i) && kind !== 'markers'), false, !name);
            });
        });
    }

    // ----- Save -----

    async function save() {
        const mine = result;
        const body = { mark: mine.mark, view: viewChanged() ? mine.view : null };
        Object.keys(KINDS).forEach((kind) => {
            const boxes = mine.shown.has(kind) ? chosen(kind) : null;  // never what the owner has not seen
            body[kind] = boxes ? boxes.map(bounds) : null;
        });
        const before = saved.digits ? saved.digits.length : 0;
        setBusy(true);
        $('find-save-btn').textContent = 'Saving';
        say('find-save-message', '');
        let problem = 'It is not known whether everything was saved.';
        try {
            const response = await fetch('/api/roi/setup', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
            });
            const data = await response.json();
            if (!data.success) {
                const text = data.message || 'Not saved. The server did not accept the boxes.';
                if (result !== mine) return;
                if (response.status === 409) {  // the result is of no use any more
                    forget();
                    say('find-message', text, true);
                } else {
                    say('find-save-message', text, true);
                }
                return;
            }
            problem = 'Everything is saved, but the regions cannot be shown.';
            if (body.view) {
                savedRotation = body.view.rotation;
                savedFisheye = body.view.fisheye_correction;
                savedTilt = [body.view.tilt_x, body.view.tilt_y];
            }
            await loadRegions();
            readAllRegions();
            if (activeStep !== 'find') loadImage();
            stepSaved('find');
            if (before && body.digits && body.digits.length !== before) {
                showHint('The number of digits changed. Enter the value of your meter on Home.');
            }
        } catch (error) {
            if (result === mine) say('find-save-message', `${problem} Reload the page. ${error.message}`, true);
        } finally {
            setBusy(false);
            if (result === mine) showSave();
        }
    }

    // ----- Step -----

    function open() {
        forget();
        $('find-moved').hidden = !(saved.markers || saved.digits || saved.analogs);
        $('find-hand-btn').hidden = ORDER.every((step) => step === 'find' || step === 'mqtt' || isDone(step));
    }

    $('find-btn').addEventListener('click', () => search());
    $('find-reload-btn').addEventListener('click', fetchAndReload);
    $('find-hand-btn').addEventListener('click', setUpByHand);
    $('find-turn-180-btn').addEventListener('click', () => turn(180));
    $('find-turn-36-btn').addEventListener('click', () => turn(36));
    $('find-number-btn').addEventListener('click', startNumbering);
    $('find-add-left-btn').addEventListener('click', () => addDigit(false));
    $('find-add-right-btn').addEventListener('click', () => addDigit(true));
    $('find-draw-digits-btn').addEventListener('click', () => draw('digits', 0));
    $('find-draw-analogs-btn').addEventListener('click', () => draw('analogs', 0));
    $('find-draw-m1-btn').addEventListener('click', () => draw('markers', 0));
    $('find-draw-m2-btn').addEventListener('click', () => draw('markers', 1));
    $('find-save-btn').addEventListener('click', save);
    $('find-cancel-btn').addEventListener('click', () => {
        forget();
        $('find-btn').focus();
    });
    Object.keys(KINDS).forEach((kind) => {
        $(`find-${kind}-list`).addEventListener('click', (event) => {
            const button = event.target.closest('button');
            if (button) act(button.dataset.act, kind, [...$(`find-${kind}-list`).children].indexOf(button.closest('li')), button);
        });
        [['mine', true], ['found', false]].forEach(([name, keep]) => $(`find-${kind}-${name}`).addEventListener('change', () => {
            result[kind].keep = keep;
            numbering = null;
            show();
        }));
    });
    canvas.addEventListener('click', (event) => {
        if (!result || overlays.mode || justDrawn) return;
        const point = getCanvasCoordinates(event);
        clicked({ x: point.x / canvas.width, y: point.y / canvas.height });
    });

    // The click that ends a drag is not a choice
    let justDrawn = false;
    canvas.addEventListener('pointerdown', () => { justDrawn = overlays.mode === 'find_select'; });

    function turn(degrees) {
        const total = result.view.rotation + degrees;
        search({ ...result.view, rotation: Number((total > 180 ? total - 360 : total).toFixed(4)) });
    }

    return {
        get reviewing() { return !!result; }, open, close: forget, paint, drawn, modeChanged,
        /** There is another image: the result belongs to the earlier one. */
        imageReplaced() {
            if (searching || result) {
                forget();
                say('find-message', 'The image was reloaded. Search again.');
            }
        },
    };
})();
