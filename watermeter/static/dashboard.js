/* Home: refreshes the reading, announces a changed status, enters the value, enlarges the crops, loads the metrics. */
(function () {
    'use strict';

    const FAILURES_BEFORE_NOTICE = 3;
    const FOLLOW_EVERY_MS = 1000;
    const FOLLOW_AT_MOST_MS = 60000;
    const METRICS_EVERY_MS = 30000;

    const byId = (id) => document.getElementById(id);
    const home = document.querySelector('.home');
    const reading = byId('reading');
    const isReading = (evt) => evt.detail.target === reading;

    function refresh() {
        window.htmx.trigger(reading, 'refresh');
    }

    // ----- Refresh: only changed digits move, only a changed status is announced -----

    let figures = null; // the digits before the swap
    let statusKey = null;
    let detailsOpen = false;
    let scrolled = 0;
    let failures = 0;

    const currentFigures = () => [...reading.querySelectorAll('.drums .figure')];

    function rollChangedDigits() {
        const now = currentFigures();
        if (figures && figures.length === now.length) {
            now.forEach((figure, i) => {
                if (figure.textContent === figures[i]) return;
                figure.parentNode.dataset.old = figures[i];
                figure.parentNode.classList.add('roll');
            });
        }
    }

    function announceChangedStatus() {
        const status = reading.querySelector('.wm-status');
        if (!status) return;
        const key = status.dataset.key;
        if (statusKey !== null && key !== statusKey) {
            const parts = [...status.querySelectorAll('.title, .text')].map((el) => el.textContent.trim());
            byId('status-announcer').textContent = parts.join('. ');
        }
        statusKey = key;
    }

    document.body.addEventListener('htmx:beforeSwap', (evt) => {
        if (!isReading(evt) || !evt.detail.shouldSwap) return;
        if (reading.querySelector('.drums')) figures = currentFigures().map((figure) => figure.textContent);
        const details = byId('reading-details');
        if (details) detailsOpen = details.open;
        scrolled = window.scrollY;
    });

    document.body.addEventListener('htmx:afterSwap', (evt) => {
        if (!isReading(evt)) return;
        failures = 0;
        home.classList.remove('unconfirmed', 'outdated');
        if (detailsOpen && byId('reading-details')) byId('reading-details').open = true;
        if (window.scrollY !== scrolled) window.scrollTo(0, scrolled); // the page was shorter for a moment
        // One main action per page
        byId('read-now').classList.toggle('primary', !reading.querySelector('.wm-status .wm-btn.primary'));
        rollChangedDigits();
        announceChangedStatus();
        noteNewerImage();
        followReading();
    });

    // ----- Without fresh data the page must not keep calling the reading accepted -----

    function onRefreshFailed(evt) {
        if (!isReading(evt)) return;
        failures += 1;
        if (failures !== FAILURES_BEFORE_NOTICE) return;
        home.classList.add('unconfirmed', 'outdated');
        if (!document.documentElement.hasAttribute('data-connection-lost')) {
            byId('status-announcer').textContent = byId('refresh-failed').querySelector('b').textContent;
        }
        statusKey = 'outdated';
    }

    ['htmx:responseError', 'htmx:sendError', 'htmx:timeout', 'htmx:swapError'].forEach((name) => {
        document.body.addEventListener(name, onRefreshFailed);
    });

    // connection.js shows its banner and hides the status. The old status stays hidden until a new one has arrived
    document.addEventListener('wm:connection-lost', () => {
        home.classList.add('unconfirmed');
        statusKey = 'outdated';
    });
    document.addEventListener('wm:connection-back', refresh);

    // Background tabs are throttled: show the current state at once when the user returns
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) return;
        failures = 0; // requests of a sleeping phone fail without meaning anything
        refresh();
    });

    // ----- Read now -----

    let followUntil = 0;
    let followTimer = null;
    let messageTimer = null;

    function showMessage(text) {
        byId('action-message').textContent = text;
        clearTimeout(messageTimer);
        messageTimer = setTimeout(() => { byId('action-message').textContent = ''; }, 5000);
    }

    /** After Read now the page asks more often until the reading is finished. */
    function followReading() {
        clearTimeout(followTimer);
        if (Date.now() > followUntil) return;
        if (reading.querySelector('[data-reading]')) followTimer = setTimeout(refresh, FOLLOW_EVERY_MS);
        else followUntil = 0;
    }

    byId('read-now').addEventListener('htmx:afterRequest', (evt) => {
        const xhr = evt.detail.xhr;
        if (evt.detail.successful) {
            showMessage('');
            followUntil = Date.now() + FOLLOW_AT_MOST_MS;
            refresh();
        } else if ([409, 429, 503].includes(xhr.status)) { // already running, too soon, no models
            showMessage(new DOMParser().parseFromString(xhr.responseText, 'text/html').body.textContent);
        } else {
            showMessage('The reading could not be started. Try again in a moment.');
        }
    });

    // ----- Enlarged crop. It is outside the refreshed part and keeps the image it was opened with -----

    const dialog = byId('crop-dialog');
    const sendButton = byId('crop-send');
    const sent = new Set(); // sending an image twice would store it twice
    let crop = null;

    function showSendState(message) {
        const done = sent.has(crop.image);
        sendButton.disabled = done || crop.sending;
        sendButton.querySelector('span').textContent = done ? 'Sent to labelling' : 'Send to labelling';
        const box = byId('crop-message');
        box.textContent = message || '';
        if (done) {
            const link = document.createElement('a');
            link.href = '/label';
            link.textContent = 'Label page';
            box.append('Sent. The image now waits on the ', link, '.');
        }
    }

    function openCrop(button) {
        const data = button.dataset;
        crop = {
            opener: button.id,
            image: button.querySelector('img').src,
            helper: data.helper,
            position: data.position,
            model: data.model,
            sending: false,
        };
        byId('crop-title').textContent = data.label;
        byId('crop-image').src = crop.image;
        byId('crop-image').alt = 'Camera image of ' + data.label;
        byId('crop-image').className = data.model;
        byId('crop-raw').textContent = data.raw;
        byId('crop-place').textContent = data.place;
        byId('crop-confidence').textContent = data.confidence;
        byId('crop-confidence-row').hidden = !data.confidence;
        byId('crop-newer').hidden = true;
        showSendState();
        dialog.showModal();
    }

    function noteNewerImage() {
        if (!dialog.open) return;
        const button = byId(crop.opener);
        if (!button || button.querySelector('img').src !== crop.image) byId('crop-newer').hidden = false;
    }

    async function sendCrop() {
        const current = crop;
        const base64 = (url) => url.slice(url.indexOf(',') + 1);
        const body = { id: current.position, image_base64: base64(current.image), model: current.model };
        if (current.helper) body.next_image_base64 = current.helper; // the next smaller dial helps while labelling
        current.sending = true;
        showSendState('Sending');
        let problem = '';
        try {
            const response = await fetch('/api/submit-training', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            const answer = await response.json();
            if (response.ok && answer.success) sent.add(current.image);
            else problem = answer.message || 'The server refused it (status ' + response.status + ').';
        } catch (error) {
            problem = 'The server did not answer.';
        }
        current.sending = false;
        if (crop === current) showSendState(problem && 'The image was not sent. ' + problem);
    }

    reading.addEventListener('click', (evt) => {
        const button = evt.target.closest('button.crop');
        if (button) openCrop(button);
        if (evt.target.closest('#enter-value')) openValue(evt.target.closest('#enter-value'));
    });
    sendButton.addEventListener('click', sendCrop);
    byId('crop-close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', (evt) => {
        if (evt.target === dialog) dialog.close(); // beside the dialog
    });
    dialog.addEventListener('close', () => {
        const button = byId(crop.opener); // a refresh may have replaced the one that was pressed
        if (button) button.focus();
    });

    // ----- Enter the value of the meter: compare and type, then confirm with the old and the new value -----

    const valueDialog = byId('value-dialog');
    const valueInput = byId('value-input');
    const meterValue = window.wmMeterValue;
    let entry = null; // null while the dialog is closed

    function valueMessage(text, fault) {
        byId('value-message').textContent = text;
        byId('value-message').className = text ? 'wm-status' + (fault ? ' fault' : '') : '';
    }

    /** The images of the reading that the field starts with, digits and dials in one row each. */
    function valueImages() {
        const rows = ['digits', 'arrows'].map((model) => {
            const row = document.createElement('div');
            reading.querySelectorAll(`.crop[data-model="${model}"]`).forEach((crop) => {
                const figure = document.createElement('figure');
                const image = document.createElement('img');
                const caption = document.createElement('figcaption');
                image.src = crop.querySelector('img').src;
                image.className = model;
                image.alt = 'Camera image of ' + crop.dataset.label;
                caption.textContent = `${crop.dataset.label}: ${crop.dataset.raw}`;
                figure.append(image, caption);
                row.append(figure);
            });
            return row;
        });
        byId('value-images').replaceChildren(...rows.filter((row) => row.children.length));
    }

    function showValueForm() {
        byId('value-title').textContent = entry.title;
        byId('value-text').textContent = meterValue.HINTS[entry.from];
        byId('value-form').hidden = false;
        byId('value-confirm').hidden = true;
        valueMessage('');
    }

    function openValue(button) {
        const { suggested, from } = button.dataset;
        entry = { title: button.textContent, suggested, from, value: null, busy: false };
        window.wmNumber.mark(valueInput, '');
        valueInput.value = suggested;
        valueImages();
        showValueForm();
        valueDialog.showModal();
        byId('value-title').focus(); // not the field: a phone would cover the images with its keyboard
        valueDialog.scrollTop = 0;
    }

    /** One step at a time. The dialog can be closed while the server works; its answer is then for nobody. */
    async function valueStep(action) {
        const current = entry;
        if (!current || current.busy) return;
        current.busy = true;
        try {
            await action(current);
        } catch (error) {
            if (entry !== current) {
                showMessage(error.message);
                return;
            }
            valueMessage(error.applied ? error.message : 'The value was not set. ' + error.message, true);
            if (error.applied) byId('value-confirm').hidden = true;
            valueDialog.scrollTop = valueDialog.scrollHeight;
        } finally {
            current.busy = false;
            refresh();
        }
    }

    byId('value-form').addEventListener('submit', (evt) => {
        evt.preventDefault();
        const entered = window.wmNumber.read(valueInput, meterValue.LIMITS);
        if (entered === null) {
            valueInput.focus();
            return;
        }
        valueStep(async (current) => {
            const old = await meterValue.accepted();
            if (entry !== current) return;
            current.value = entered.toFixed(old.decimals);
            current.unit = old.unit;
            const untouched = current.from === 'reading' && current.value === current.suggested;
            byId('value-title').textContent = 'Set the value?';
            byId('value-text').textContent = meterValue.question(old, current.value, untouched);
            byId('value-form').hidden = true;
            byId('value-confirm').hidden = false;
            valueMessage('');
            byId('value-title').focus();
        });
    });

    byId('value-set').addEventListener('click', (evt) => {
        if (evt.detail > 1) return; // the second half of a double click on Continue
        valueStep(async (current) => {
            const data = await meterValue.send(current.value, () => {
                if (entry === current) valueMessage('Waiting for the running reading to finish');
            });
            if (entry === current) {
                byId('enter-value')?.removeAttribute('id'); // the next refresh takes it away, so it must not get the focus
                valueDialog.close(); // the status says that the value was set by hand
            } else {
                showMessage(data.message || `The value is set to ${current.value} ${current.unit}.`);
            }
        });
    });

    byId('value-back').addEventListener('click', () => {
        if (entry.busy) return;
        showValueForm();
        valueInput.focus();
    });
    byId('value-cancel').addEventListener('click', () => valueDialog.close());
    valueDialog.addEventListener('close', () => {
        entry = null;
        (byId('enter-value') || byId('read-now')).focus({ preventScroll: true });
    });

    // ----- Pipeline metrics -----

    const percent = (x) => (x === null || x === undefined ? 'no data' : (x * 100).toFixed(1) + ' %');
    const decimals = (x) => (x === null || x === undefined ? 'no data' : Number(x).toFixed(3));

    function metricRows(data) {
        const total = data.readings_total;
        const rows = [
            ['Readings OK / failed', total.ok + ' / ' + (total.alignment_failed + total.inference_failed)],
            ['Failure rate, last hour', percent(data.failure_rate_1h)],
            ['Failure rate, last 24 hours', percent(data.failure_rate_24h)],
        ];
        ['M1', 'M2'].forEach((marker) => {
            const match = data.marker_match_confidence[marker];
            if (match && match.count > 0) {
                rows.push([marker + ' confidence, median / minimum', decimals(match.median) + ' / ' + decimals(match.min)]);
            }
            rows.push([marker + ' not found', String(data.marker_detection_failures_total[marker] || 0)]);
        });
        return rows;
    }

    function showMetrics(rows) {
        byId('pipeline-health-body').replaceChildren(...rows.map(([label, value]) => {
            const row = document.createElement('div');
            const term = document.createElement('dt');
            const detail = document.createElement('dd');
            term.textContent = label;
            detail.textContent = value;
            detail.className = 'wm-num';
            row.append(term, detail);
            return row;
        }));
    }

    async function loadMetrics() {
        const body = byId('pipeline-health-body');
        try {
            const response = await fetch(body.dataset.metricsUrl);
            if (!response.ok) throw new Error('HTTP ' + response.status);
            showMetrics(metricRows(await response.json()));
        } catch (error) {
            showMetrics([['Metrics', 'not available']]); // old numbers would look current
        }
    }

    loadMetrics();
    setInterval(loadMetrics, METRICS_EVERY_MS);
})();
