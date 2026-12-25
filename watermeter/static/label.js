/* Label page: shows one image after the other and saves what is entered on the keypad or the keyboard. */
(function () {
    'use strict';

    const GUARD_MS = 250; // an entry that began earlier cannot be meant for the new image
    const TIMEOUT_MS = 20000;
    const SLOW_MS = 400;
    const MAX_SKIPPED = 50; // the server looks at the last 50
    const UNDO_KEY = 'wm-label-undo';
    const NO_ANSWER = 'The server did not answer. ';
    const WAITING = 'Waiting for the server.';

    const byId = (id) => document.getElementById(id);

    let current = null; // the image on show; every entry goes to this object
    let shownAt = 0;
    let broken = false;
    let whole = ''; // first digit of a dial value
    let busy = false;
    let steps = 0; // changes with every step, so that counts from before it are recognised
    let next = null; // promise of the image after the current one
    let skipped = [];
    let undoStep = null;
    let unanswered = null; // a label or deletion whose outcome is unknown
    let counts = { digits: 0, arrows: 0 };

    // ----- Server -----

    /** Status and answer. Throws if there is none. After a 401 auth.js leads to the login page: the page stays busy. */
    async function request(url, body) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
        const options = { cache: 'no-store', signal: controller.signal };
        if (body) {
            options.method = 'POST';
            options.headers = { 'Content-Type': 'application/json' };
            options.body = JSON.stringify(body);
        }
        try {
            const response = await fetch(url, options);
            if (response.status === 401) return await new Promise(() => {});
            const data = await response.json().catch((error) => {
                if (response.ok) throw error; // cut off: the outcome is unknown
                return {};
            });
            return { ok: response.ok, status: response.status, data };
        } finally {
            clearTimeout(timer);
        }
    }

    /** An image that waits for a label, or null if there is none. */
    async function fetchImage(params) {
        const before = steps;
        const answer = await request('/api/label/next-image?' + new URLSearchParams(params));
        if (!answer.ok) throw new Error(answer.data.message || 'status ' + answer.status);
        const remaining = answer.data.has_images ? answer.data.remaining : { digits: 0, arrows: 0 };
        if (before === steps) showCounts(remaining);
        return answer.data.has_images ? answer.data : null;
    }

    const excluding = (names) => names.slice(-MAX_SKIPPED).map((name) => ['exclude', name]);

    function preload() {
        next = fetchImage(excluding([...skipped, current.filename])).catch(() => null);
    }

    // ----- Display -----

    function showCounts(remaining) {
        counts = { digits: remaining.digits, arrows: remaining.arrows };
        byId('remaining-digits').textContent = counts.digits;
        byId('remaining-arrows').textContent = counts.arrows;
    }

    function count(type, change) {
        showCounts({ ...counts, [type]: Math.max(0, counts[type] + change) });
    }

    const showProblem = (text) => { byId('message').textContent = text; };
    const showStep = (text) => { byId('last-step').textContent = text; };

    /** Disabling or hiding a focused button would lose the place of a keyboard user. */
    function keepFocus() {
        const element = document.activeElement;
        if (element && element.closest('.label-page') && (element.disabled || element.closest('[hidden]'))) {
            byId('label-view').focus();
        }
    }

    function showEntry(text) {
        byId('entry').textContent = text;
        if (!current) return;
        const dial = current.model_type === 'arrows';
        let hint = 'Press the digit, or N if it cannot be read.';
        if (dial) hint = whole ? 'Now press the tenth.' : 'Press the whole number, then the tenth.';
        byId('instructions').textContent = hint;
    }

    /** view: label-images, no-images, load-failed */
    function showView(view) {
        for (const id of ['label-images', 'no-images', 'load-failed', 'loading']) byId(id).hidden = id !== view;
        byId('label-entry').hidden = !current;
        byId('skip').disabled = byId('delete').disabled = !current;
        keepFocus();
    }

    function setUndo(step) {
        undoStep = step;
        byId('undo').disabled = !step;
        keepFocus();
        try {
            if (step) sessionStorage.setItem(UNDO_KEY, JSON.stringify(step));
            else sessionStorage.removeItem(UNDO_KEY);
        } catch (error) { /* storage switched off: undo works until the page is left */ }
    }

    /** The suggested value as it would be entered, or '' if it is none. */
    function suggestion(image) {
        const hint = String(image.label_hint || '');
        if (image.model_type === 'digits') return /^(\d|NAN)$/.test(hint) ? hint : '';
        if (!/^\d(\.\d)?$/.test(hint)) return '';
        return hint.length === 1 ? hint + '.0' : hint;
    }

    async function setImage(element, base64) {
        element.src = 'data:image/jpeg;base64,' + base64;
        try {
            await element.decode();
            return true;
        } catch (error) {
            return false;
        }
    }

    async function show(image) {
        whole = '';
        if (!image) {
            current = null;
            next = null;
            showView('no-images');
            return;
        }
        const dial = image.model_type === 'arrows';
        const [readable, helper] = await Promise.all([
            setImage(byId('current-image'), image.image_base64),
            image.next_image_base64 ? setImage(byId('next-image'), image.next_image_base64) : false,
        ]);
        current = image;
        broken = !readable;
        byId('current-image').hidden = broken;
        byId('current-image').alt = dial ? 'Dial to label' : 'Digit to label';
        byId('image-broken').hidden = !broken;
        byId('next-image-container').hidden = !helper;
        byId('image-type').textContent = dial ? 'Dial' : 'Digit';
        byId('key-nan').hidden = dial;
        byId('key-clear').hidden = !dial;
        byId('label-hint-value').textContent = suggestion(image);
        byId('label-hint').hidden = broken || !suggestion(image);
        showEntry('');
        showView('label-images');
        shownAt = performance.now();
        if (!next) preload();
    }

    // ----- Steps. One at a time; input during a step is dropped, not kept for later -----

    async function run(work) {
        if (busy) return;
        busy = true;
        steps += 1;
        const slow = setTimeout(() => {
            byId('label-main').setAttribute('aria-busy', 'true');
            showStep(WAITING);
        }, SLOW_MS);
        try {
            await work();
        } finally {
            clearTimeout(slow);
            byId('label-main').removeAttribute('aria-busy');
            if (byId('last-step').textContent === WAITING) showStep('');
            busy = false;
        }
    }

    /** Show the image after the one that was just dealt with. */
    async function advance() {
        const last = current;
        const ready = next;
        steps += 1; // from here on the server counts without the image
        next = null;
        try {
            let image = ready && (await ready);
            // A skipped image comes only after those that arrived since; the last one may not come again
            if (!image || skipped.includes(image.filename) || (last && image.filename === last.filename)) {
                image = await fetchImage(excluding(skipped));
            }
            await show(image);
            return image;
        } catch (error) {
            current = null;
            showView('load-failed');
            return null;
        }
    }

    /** Label (label given) or delete the image on show. */
    async function finish(label) {
        const image = current;
        const target = { filename: image.filename, model_type: image.model_type };
        const done = label === null ? 'Deleted' : 'Saved as ' + label;
        let answer;
        try {
            answer = await request('/api/label/' + (label === null ? 'delete' : 'submit'),
                label === null ? target : { ...target, label });
        } catch (error) {
            unanswered = unanswered && unanswered.image === image ? unanswered : { image, done };
            retry(NO_ANSWER + 'The image is still here: try again.');
            return;
        }
        if (answer.ok && answer.data.success) {
            showProblem('');
            showStep(done + '.');
            setUndo(answer.data.undo);
        } else if (answer.status === 404) {
            const saved = unanswered && unanswered.image === image;
            showProblem(saved
                ? 'The first attempt had worked after all: ' + unanswered.done + '. It cannot be undone here.'
                : 'That image was already labelled or deleted elsewhere. Nothing was changed.');
            showStep('');
            setUndo(null);
        } else {
            retry('Nothing was saved. ' + (answer.data.message || 'The server refused it (status ' + answer.status + ').'));
            return;
        }
        unanswered = null;
        skipped = skipped.filter((name) => name !== image.filename);
        count(image.model_type, -1);
        await advance();
    }

    function retry(problem) {
        whole = '';
        showEntry('');
        showProblem(problem);
    }

    async function skip() {
        const image = current;
        skipped = [...skipped.filter((name) => name !== image.filename), image.filename].slice(-MAX_SKIPPED);
        showProblem('');
        const following = await advance();
        const same = following && following.filename === image.filename;
        showStep(same ? 'No other image is waiting.' : 'Skipped.');
    }

    async function undo() {
        const step = undoStep;
        const previous = current;
        let answer;
        try {
            answer = await request('/api/label/undo', step);
        } catch (error) {
            retry(NO_ANSWER + 'Try Undo again.');
            return;
        }
        if (!answer.ok) {
            if ([400, 409, 422].includes(answer.status)) setUndo(null); // it will never work
            retry(answer.data.message || 'Undo failed (status ' + answer.status + ').');
            return;
        }
        setUndo(null);
        showProblem('');
        showStep(step.label === null ? 'Deletion undone.' : 'Label ' + step.label + ' undone.');
        count(step.type, 1);
        steps += 1;
        try {
            const image = await fetchImage({ filename: step.name, model_type: step.type });
            next = previous && Promise.resolve(previous); // go on where the user was
            await show(image);
        } catch (error) {
            retry('The image is unlabelled again, but it could not be loaded. It will come up later.');
        }
    }

    // ----- Input: the same for keys and buttons -----

    /** time: when the key, the mouse button or the finger went down */
    function press(key, time) {
        if (busy) return;
        if (key === 'u') {
            if (undoStep) run(undo);
            return;
        }
        if (!current || time < shownAt + GUARD_MS) return;
        if (key === 's') run(skip);
        else if (key === 'd') run(() => finish(null));
        else if (broken) return;
        else if (key === 'enter') {
            if (suggestion(current)) save(suggestion(current));
        } else if (current.model_type === 'digits') {
            if (key === 'n') save('NAN');
            else if (/^\d$/.test(key)) save(key);
        } else if (key === 'backspace') {
            whole = '';
            showEntry('');
        } else if (/^\d$/.test(key)) {
            if (whole) save(whole + '.' + key);
            else {
                whole = key;
                showEntry(key + '.');
            }
        }
    }

    function save(label) {
        showEntry(label);
        run(() => finish(label));
    }

    let began = 0; // when a button was pressed down; the click comes with the release

    document.addEventListener('keydown', (evt) => {
        if (evt.defaultPrevented || evt.isComposing || evt.ctrlKey || evt.altKey || evt.metaKey) return;
        if (evt.target.closest('input, textarea, select, [contenteditable], dialog')) return;
        if (document.querySelector('dialog[open]')) return;
        const key = evt.key.toLowerCase();
        if ((key === 'enter' || key === ' ') && evt.target.closest('a, button')) {
            if (evt.repeat) evt.preventDefault(); // the browser would press the button again and again
            else began = evt.timeStamp;
            return;
        }
        if (!/^([0-9nusd]|backspace|enter)$/.test(key)) return;
        evt.preventDefault();
        if (!evt.repeat) press(key, evt.timeStamp);
    });

    const panel = document.querySelector('.label-panel');
    document.addEventListener('pointerdown', (evt) => { began = evt.timeStamp; });
    // A click does not take the focus: Enter would then press this button instead of using a suggestion
    panel.addEventListener('mousedown', (evt) => evt.preventDefault());
    panel.addEventListener('click', (evt) => {
        const button = evt.target.closest('button');
        if (!button) return;
        press(button.id === 'label-hint' ? 'enter' : button.dataset.key, began || evt.timeStamp);
        began = 0; // screen readers click without pressing down
    });

    // ----- Start, and images that arrive while none is on show -----

    function load() {
        if (!current) run(advance);
    }

    byId('check-again').addEventListener('click', load);
    byId('try-again').addEventListener('click', load);
    document.addEventListener('wm:connection-back', load);
    document.addEventListener('visibilitychange', () => {
        if (document.hidden || busy) return;
        if (current) preload(); // the counts and the next image may be old
        else load();
    });

    let stored = null;
    try {
        stored = JSON.parse(sessionStorage.getItem(UNDO_KEY));
    } catch (error) { /* storage switched off */ }
    setUndo(stored);
    load();
})();
