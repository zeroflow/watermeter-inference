// Calibration tab: collection session, calibration job, per-dial preview + manual pivot.
(function () {
    'use strict';

    const FAST_POLL_MS = 3000;
    const SLOW_POLL_MS = 30000;
    const SOURCE_LABELS = {
        needle_axes: 'Centre measured from the needle',
        parallax: 'Centre calculated from the other dials',
        manual: 'Centre set by hand',
        tick_centre: 'Centre estimated from the scale, less precise',
    };

    let status = null;
    let pollTimer = null;
    let pivotEdit = null; // id of the dial whose centre is being set
    const cards = {};     // per dial: its elements, updated in place so that nothing loses the focus

    const $ = (id) => document.getElementById(id);

    function showMessage(text, isError) {
        const el = $('cal-message');
        el.textContent = text;
        el.className = 'wm-status wm-toast' + (isError ? ' fault' : '');
        clearTimeout(showMessage.timer);
        showMessage.timer = setTimeout(() => { el.textContent = ''; }, 6000);
    }

    async function api(method, url, body) {
        const opts = { method, headers: {} };
        if (body !== undefined) {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(body);
        }
        const resp = await fetch(url, opts);
        let data = {};
        try { data = await resp.json(); } catch (e) { /* empty body */ }
        if (!resp.ok || data.success === false) {
            throw new Error(data.message || ('HTTP ' + resp.status));
        }
        return data;
    }

    const dialName = (id) => id.replace(/^analog_(\d+)$/, 'A$1');
    // Messages of the service use the internal names
    const withDialNames = (text) => String(text).replace(/\banalog_(\d+)\b/g, 'A$1');
    const time = (iso) => window.wmTime.format(iso) || iso || '';

    function setText(el, text) {
        if (el.textContent !== text) el.textContent = text;  // an unchanged status is not announced again
    }

    function duration(seconds) {
        const min = Math.floor(seconds / 60);
        const h = Math.floor(min / 60);
        return h ? `${h} h ${min % 60} min` : `${min} min`;
    }

    function jobBusy(st) {
        return st && st.session.job && st.session.job.state === 'running';
    }

    // --- rendering -----------------------------------------------------------------------------

    function problemsOf(st) {
        const cal = st.calibration;
        const job = st.session.job || {};
        const problems = [];
        if (st.no_needle && st.no_needle.length) {
            problems.push(`Hardly any needle colour was found in ${st.no_needle.map(dialName).join(', ')}. ` +
                'Do not calibrate before the Dials step of the ROI setup shows right values.');
        }
        if (job.state === 'failed' && job.message) problems.push(`The last calibration failed: ${withDialNames(job.message)}`);
        if (!cal) return problems;
        const failed = (cal.report && cal.report.failed) || {};
        const uncorrected = 'It is read without correction.';
        st.analog_ids.forEach((id) => {
            const d = cal.dials[id];
            if (failed[id]) problems.push(`${dialName(id)} could not be calibrated: ${withDialNames(failed[id])}. ${uncorrected}`);
            else if (!d) problems.push(`${dialName(id)} is not calibrated. ${uncorrected}`);
            else if (d.stale && !cal.outdated) problems.push(`${dialName(id)} was moved in the ROI setup. ${uncorrected} Calibrate again.`);
        });
        return problems;
    }

    /** Centres set by hand that do not match the measurement. New images would not help. */
    function doubtfulCentres(st) {
        const cal = st.calibration;
        const measured = (cal && cal.report && cal.report.dials) || {};
        return st.analog_ids.filter((id) => cal && cal.dials[id] && !cal.dials[id].stale
            && cal.dials[id].pivot_source === 'manual' && (measured[id] || {}).override_off_px)
            .map((id) => `The centre of ${dialName(id)} set by hand is ` +
                `${Math.round(measured[id].override_off_px)} pixels ` +
                'beside the measured one. Select \u201cUse automatic centre\u201d there unless you are sure.');
    }

    /** Centres set by hand in an earlier picture. No problem: they are measured or calculated now. */
    function droppedCentres(st) {
        const ids = (st.calibration && !st.calibration.outdated && st.calibration.report
            && st.calibration.report.dropped_centres) || [];
        return ids.length ? `The centre of ${ids.map(dialName).join(', ')} set by hand belonged to an earlier picture ` +
            'and was dropped. Set it again if the automatic one is wrong.' : '';
    }

    /** Dials of an earlier calibration in a picture that is darker than its limit. */
    function darkNeedles(st) {
        const ids = st.needle_cut_off || [];
        return ids.length ? `In a dark image, a part of the needle of ${ids.map(dialName).join(', ')} is not recognised, so the value ` +
            'can be off. Calibrate again: the new calibration adapts to the dark image.' : '';
    }

    function renderStatus(st) {
        const cal = st.calibration;
        const problems = [...problemsOf(st), ...doubtfulCentres(st)];
        const texts = [];
        if (cal) {
            const active = st.analog_ids.filter((id) => cal.dials[id] && !cal.dials[id].stale).length;
            texts.push(`${active} of ${st.analog_ids.length} dials are corrected, calibrated ${time(cal.created_at)}.`);
            const rep = cal.report || {};
            const before = rep.previous && rep.previous.mae;
            if (rep.calibrated && rep.calibrated.mae_after != null && before != null) {
                texts.push(`The dials contradict each other by ${rep.calibrated.mae_after.toFixed(3)} on average, ` +
                    `${before.toFixed(3)} with the calibration before, in the same images.`);
            } else if (rep.opencv && rep.calibrated && rep.opencv.mae != null && rep.calibrated.mae_after != null) {
                texts.push(`The dials contradict each other by ${rep.calibrated.mae_after.toFixed(3)} on average, ` +
                    `${rep.opencv.mae.toFixed(3)} without the calibration.`);
            }
        } else if (!st.analog_ids.length) {
            texts.push('First draw the dials in the ROI setup. A meter without dials needs no calibration.');
        } else if (!st.session.collecting && !jobBusy(st)) {
            texts.push('Collect images first. Until then the dials are read without correction.');
        }
        if (droppedCentres(st)) texts.push(droppedCentres(st));
        if (darkNeedles(st)) texts.push(darkNeedles(st));
        setText($('cal-status-title'), jobBusy(st) ? 'Calibrating' : st.session.collecting ? 'Collecting images'
            : !cal ? 'Not calibrated' : cal.outdated ? 'The calibration is not used' : problems.length ? 'Calibrated with problems' : 'Calibrated');
        setText($('cal-status-text'), texts.join(' '));
        const list = $('cal-problems');
        if (list.dataset.shown !== problems.join('\n')) {
            list.dataset.shown = problems.join('\n');
            list.replaceChildren(...problems.map((text) => {
                const item = document.createElement('li');
                item.textContent = text;
                return item;
            }));
            list.hidden = problems.length === 0;
        }
        $('cal-status').classList.toggle('check', problems.length > 0);
        window.wmCamera.show(st.camera);
    }

    /** One main button: the one for the step that comes next. */
    function renderNextStep(st) {
        const s = st.session;
        const enough = s.frames_usable && s.frames_on_disk >= s.min_frames;
        const outdated = st.calibration && st.calibration.outdated;
        const upToDate = st.calibration && !outdated && problemsOf(st).length === 0;
        let next = null;
        if (pivotEdit || s.collecting || jobBusy(st) || st.camera.state === 'question') next = null;
        else if (enough && (outdated || (s.job || {}).state === 'idle')) next = 'run-btn';
        else if (!upToDate) next = 'collect-start';
        ['run-btn', 'collect-start'].forEach((id) => $(id).classList.toggle('primary', id === next));
    }

    function renderCollect(st) {
        const s = st.session;
        const stopHadFocus = document.activeElement === $('collect-stop');
        $('collect-idle').hidden = s.collecting;
        $('collect-running').hidden = !s.collecting;
        $('collect-start').disabled = jobBusy(st) || !st.analog_ids.length;
        if (stopHadFocus && !s.collecting) $('collect-start').focus();
        if (!s.collecting || !s.target) return;
        const elapsed = s.elapsed_seconds || 0;
        const byCount = s.target.type === 'frames';
        const share = byCount ? s.frames / s.target.value : elapsed / (s.target.value * 3600);
        const parts = byCount
            ? [`${s.frames} of ${s.target.value} images`, `running for ${duration(elapsed)}`]
            : [`${duration(elapsed)} of ${s.target.value} h`, `${s.frames} images`];
        if (s.frames_on_disk > s.frames) parts.push(`${s.frames_on_disk - s.frames} more could not be aligned`);
        if (st.camera.state === 'question') parts.push('waiting for your answer above');
        $('collect-bar').value = Math.min(100, Math.round(share * 100));
        setText($('collect-text'), parts.join(', '));
    }

    function renderRun(st) {
        const s = st.session, job = s.job || {};
        const busy = jobBusy(st);
        $('run-btn').disabled = busy || !s.frames_usable || s.frames_on_disk < s.min_frames;
        $('run-progress').hidden = !busy;
        let text = `${s.frames_on_disk} images are ready.`;
        if (busy) {
            const p = job.progress;
            text = 'Starting';
            $('run-progress').value = 2;
            if (p && p.total) {
                const align = p.stage === 'align';
                text = `${align ? 'Aligning images' : 'Measuring dials'}: ${p.done} of ${p.total}`;
                $('run-progress').value = 100 * (align ? 0.9 * p.done / p.total : 0.9 + 0.1 * p.done / p.total);
            }
        } else if (s.frames_on_disk && st.camera.state === 'question') {
            text = `${s.frames_on_disk} images wait for your answer above.`;
        } else if (s.frames_on_disk && !s.frames_usable) {
            text = `${s.frames_on_disk} images are from an earlier camera position and are not used. ` +
                '\u201cStart collecting\u201d deletes them.';
        } else if (s.frames_on_disk < s.min_frames) {
            text = `${s.frames_on_disk} images collected, at least ${s.min_frames} are needed.`;
        } else if (job.state === 'done') {
            text = `Calibrated ${time(job.finished_at)}. ${text}`;
        }
        setText($('run-text'), text);
    }

    const DIAL_CARD = `
        <h3></h3>
        <div class="cal-image">
            <img alt="">
            <span class="cal-pivot" hidden></span>
            <p hidden>No reading yet</p>
        </div>
        <dl>
            <div><dt>Measured</dt><dd class="measured"></dd></div>
            <div><dt>Corrected</dt><dd class="corrected"></dd></div>
        </dl>
        <p class="wm-muted cal-source"></p>
        <div class="step-actions cal-idle">
            <button type="button" class="wm-btn small set">Set centre</button>
            <button type="button" class="wm-btn small auto">Use automatic centre</button>
        </div>
        <form class="cal-edit" novalidate hidden>
            <p class="wm-muted">Select the centre of the needle in the image, or enter it in pixels.</p>
            <div class="wm-field"><label>Left</label><input type="text" inputmode="decimal" autocomplete="off" class="wm-input x"></div>
            <div class="wm-field"><label>Top</label><input type="text" inputmode="decimal" autocomplete="off" class="wm-input y"></div>
            <div class="step-actions">
                <button type="submit" class="wm-btn small primary">Apply centre</button>
                <button type="button" class="wm-btn small cancel">Cancel</button>
            </div>
        </form>`;

    function makeCard(id) {
        const root = document.createElement('article');
        root.className = 'cal-dial';
        root.innerHTML = DIAL_CARD;
        const find = (selector) => root.querySelector(selector);
        const card = {
            root, img: find('img'), marker: find('.cal-pivot'), missing: find('.cal-image p'), box: find('.cal-image'),
            measured: find('.measured'), corrected: find('.corrected'), source: find('.cal-source'),
            idle: find('.cal-idle'), edit: find('.cal-edit'), set: find('.set'), auto: find('.auto'),
            x: find('.x'), y: find('.y'),
        };
        find('h3').textContent = dialName(id);
        card.img.alt = `Dial ${dialName(id)}`;
        card.set.setAttribute('aria-label', `Set centre of ${dialName(id)}`);
        card.auto.setAttribute('aria-label', `Use automatic centre of ${dialName(id)}`);
        [['x', 'label'], ['y', 'div + div label']].forEach(([key, label]) => {
            card[key].id = `pivot-${id}-${key}`;
            card.edit.querySelector(label).htmlFor = card[key].id;
            card[key].addEventListener('input', () => showMarker(card));
        });
        card.img.addEventListener('load', () => { card.missing.hidden = true; card.img.hidden = false; });
        card.img.addEventListener('error', () => { card.missing.hidden = false; card.img.hidden = true; });
        card.img.addEventListener('click', (event) => { if (pivotEdit === id) placePivot(event, card); });
        card.set.addEventListener('click', () => startPivot(id));
        card.auto.addEventListener('click', () => clearPivot(id));
        find('.cancel').addEventListener('click', endPivot);
        card.edit.addEventListener('submit', (event) => { event.preventDefault(); applyPivot(id); });
        return card;
    }

    function readingText(reading, none) {
        return reading ? `${reading.value.toFixed(2)}, ${reading.angle.toFixed(1)}\u00b0` : none;
    }

    /** Where the centre comes from. A calculated one is less certain where the needle was not seen. */
    function sourceText(st, id) {
        const d = st.calibration ? st.calibration.dials[id] : null;
        if (!d) return '';
        if (st.calibration.outdated) return 'Calibrated for another picture';
        if (d.stale) return 'Moved in the ROI setup since the calibration';
        const label = SOURCE_LABELS[d.pivot_source] || '';
        const report = (st.calibration.report && st.calibration.report.dials) || {};
        const seen = (report[id] || {}).seen || [];
        if (d.pivot_source !== 'parallax' || !seen.length || seen.length === 10) return label;
        const numbers = seen.length > 1 ? `${seen.slice(0, -1).join(', ')} and ${seen[seen.length - 1]}` : seen[0];
        return `${label}. The needle was only seen near ${numbers}. Elsewhere it can be read up to about 0.2 off. ` +
            'Home tells you if that becomes too much.';
    }

    function renderDials(st) {
        const grid = $('dial-grid');
        if (st.analog_ids.some((id) => !cards[id]) || Object.keys(cards).length !== st.analog_ids.length) {
            Object.keys(cards).forEach((id) => delete cards[id]);
            st.analog_ids.forEach((id) => { cards[id] = makeCard(id); });
            grid.replaceChildren(...st.analog_ids.map((id) => cards[id].root));
            pivotEdit = null;
        }
        const busy = jobBusy(st);
        st.analog_ids.forEach((id) => {
            const card = cards[id];
            const d = st.calibration ? st.calibration.dials[id] : null;
            const reading = (st.readings || {})[id];
            const editing = pivotEdit === id;
            setText(card.measured, readingText(reading && reading.measured, 'No needle found'));
            setText(card.corrected, readingText(reading && reading.corrected, d && !d.stale ? 'No needle found' : 'Not calibrated'));
            if (!reading) [card.measured, card.corrected].forEach((el) => setText(el, 'No reading yet'));
            setText(card.source, sourceText(st, id));
            card.idle.hidden = editing;
            card.edit.hidden = !editing;
            card.box.classList.toggle('editing', editing);
            card.set.disabled = busy || !reading || (pivotEdit !== null && !editing);
            // Also if the centre is only remembered for the next calibration: a refused one names this button
            const byHand = (st.calibration && st.calibration.pivot_overrides) || {};
            card.auto.hidden = !(d && (d.pivot_source === 'manual' || byHand[id]));
            card.auto.disabled = busy;
            // The image stays as it is while its centre is being set
            if (!editing) card.img.src = `/api/calibration/preview/${id}.jpg?t=${Date.now()}`;
        });
    }

    function render() {
        if (!status) return;
        renderDials(status);
        renderStatus(status);
        renderCollect(status);
        renderRun(status);
        renderNextStep(status);
    }

    // --- centre of the needle ------------------------------------------------------------------

    function startPivot(id) {
        const card = cards[id];
        const d = status.calibration ? status.calibration.dials[id] : null;
        const [x, y] = d && d.pivot && !d.stale ? d.pivot : [card.img.naturalWidth / 2, card.img.naturalHeight / 2];
        pivotEdit = id;
        card.x.value = Number(x).toFixed(1);
        card.y.value = Number(y).toFixed(1);
        readPivot(card);
        render();
        showMarker(card);
        card.x.focus();
    }

    function endPivot() {
        const card = cards[pivotEdit];
        pivotEdit = null;
        card.marker.hidden = true;
        render();
        card.set.focus();
    }

    /** Both fields, or null after marking what is wrong. */
    function readPivot(card) {
        const x = window.wmNumber.read(card.x, { min: 0, max: card.img.naturalWidth - 1 });
        const y = window.wmNumber.read(card.y, { min: 0, max: card.img.naturalHeight - 1 });
        return x === null || y === null ? null : { x, y };
    }

    function showMarker(card) {
        const x = window.wmNumber.parse(card.x.value), y = window.wmNumber.parse(card.y.value);
        card.marker.hidden = x === null || y === null || !card.img.naturalWidth;
        card.marker.style.left = `${100 * x / card.img.naturalWidth}%`;
        card.marker.style.top = `${100 * y / card.img.naturalHeight}%`;
    }

    function placePivot(event, card) {
        const rect = card.img.getBoundingClientRect();
        card.x.value = ((event.clientX - rect.left) * card.img.naturalWidth / rect.width).toFixed(1);
        card.y.value = ((event.clientY - rect.top) * card.img.naturalHeight / rect.height).toFixed(1);
        readPivot(card);
        showMarker(card);
    }

    // --- actions -------------------------------------------------------------------------------

    async function act(request, done, failed) {
        try {
            await request();
            showMessage(done, false);
            return true;
        } catch (e) {
            showMessage(`${failed} ${withDialNames(e.message)}`, true);
            return false;
        } finally {
            await poll();
        }
    }

    async function applyPivot(id) {
        const pivot = readPivot(cards[id]);
        if (!pivot) return;
        const applied = await act(() => api('POST', `/api/calibration/pivot/${id}`, pivot),
            `The centre of ${dialName(id)} is set. Calibrating again.`, 'The centre was not set.');
        if (applied && pivotEdit === id) endPivot();
    }

    const clearPivot = (id) => act(() => api('DELETE', `/api/calibration/pivot/${id}`),
        `${dialName(id)} uses the automatic centre again. Calibrating again.`, 'The centre was not changed.');

    function startCollecting() {
        const type = document.querySelector('input[name="target-type"]:checked').value;
        const value = Number($(type === 'hours' ? 'target-hours' : 'target-frames').value);
        const old = status ? status.session.frames_on_disk : 0;
        if (old && !confirm(`Delete the ${old} collected images and start again? The current calibration stays until the new one is ready.`)) return;
        act(() => api('POST', '/api/calibration/collect/start', { type, value }),
            'Collecting has started.', 'Collecting was not started.');
    }

    const stopCollecting = () => act(() => api('POST', '/api/calibration/collect/stop'),
        'Collecting has stopped. The images are kept.', 'Collecting was not stopped.');

    const runCalibration = () => act(() => api('POST', '/api/calibration/run'),
        'The calibration has started.', 'The calibration was not started.');

    // --- polling -------------------------------------------------------------------------------

    async function poll() {
        clearTimeout(pollTimer);
        try {
            const data = await api('GET', '/api/calibration/status');
            status = data;
            render();
        } catch (e) {
            showMessage(`The status cannot be loaded. ${e.message}`, true);
        }
        const fast = status && (status.session.collecting || jobBusy(status));
        pollTimer = setTimeout(poll, fast ? FAST_POLL_MS : SLOW_POLL_MS);
    }

    document.addEventListener('DOMContentLoaded', () => {
        window.wmCamera.onAnswer = poll;
        $('collect-start').addEventListener('click', startCollecting);
        $('collect-stop').addEventListener('click', stopCollecting);
        $('run-btn').addEventListener('click', runCalibration);
        // Typing a number chooses its target
        ['hours', 'frames'].forEach((type) => $(`target-${type}`).addEventListener('input', () => {
            document.querySelector(`input[name="target-type"][value="${type}"]`).checked = true;
        }));
        document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && pivotEdit) endPivot(); });
        poll();
    });
})();
