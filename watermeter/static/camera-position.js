// Says on the ROI and the Calibration page that the camera was moved, or asks. The texts come from the server.
window.wmCamera = (function () {
    'use strict';

    const $ = (id) => document.getElementById(id);
    let view = null;
    let onAnswer = () => {};

    function show(camera) {
        const asks = camera.state === 'question';
        view = camera.view;
        // An unchanged text is not announced again
        if ($('camera-title').textContent !== camera.title) $('camera-title').textContent = camera.title;
        if ($('camera-text').textContent !== camera.text) $('camera-text').textContent = camera.text;
        $('camera-answers').hidden = !asks;
        const link = $('camera-link');
        if (link) link.hidden = asks;
        $('camera-position').hidden = camera.state === 'ok';
    }

    async function refresh() {
        try {
            const response = await fetch('/api/camera-position');
            const data = await response.json();
            if (data.success) show(data.camera);
        } catch (error) { /* connection.js reports a lost connection */ }
    }

    async function answer(moved) {
        const buttons = [$('camera-yes'), $('camera-no')];
        buttons.forEach((button) => { button.disabled = true; });
        $('camera-failed').textContent = '';
        try {
            const response = await fetch('/api/camera-position/answer', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ moved, view }),
            });
            const data = await response.json();
            if (data.camera) show(data.camera);
            if (!data.success) $('camera-failed').textContent = `${data.message}.`;
            else $('camera-title').focus();  // the buttons are gone
            onAnswer();
        } catch (error) {
            $('camera-failed').textContent = `The answer was not saved. ${error.message}`;
        } finally {
            buttons.forEach((button) => { button.disabled = false; });
        }
    }

    $('camera-yes').addEventListener('click', () => answer(true));
    $('camera-no').addEventListener('click', () => answer(false));

    return { show, refresh, set onAnswer(action) { onAnswer = action; } };
})();
