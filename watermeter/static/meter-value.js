/*
 * Entering the value of the meter, for Home and the Config page: what the field starts with, the question before a
 * change, and the request. The only place in the web UI that calls /api/set-value. Needs number.js.
 */
(function () {
    'use strict';

    const LIMITS = { min: 0, max: 999999.9999 }; // of the server
    const COMPARE = 'Compare every digit with your meter and correct what is wrong. Point and comma both work.';
    const HINTS = {
        reading: 'Filled in with what the camera read. ' + COMPARE,
        value: 'Filled in with the stored value. ' + COMPARE,
        '': 'Type the number that your meter shows, with a point or a comma, such as 12.5.',
    };

    /** The value that counts now. It can change while a page is open, so ask right before the question. */
    async function accepted() {
        const response = await fetch('/api/accepted-reading');
        if (!response.ok) throw new Error('Status ' + response.status);
        return response.json();
    }

    /** What the user has to confirm, with the old and the new value. untouched: the field still holds the reading. */
    function question(old, value, untouched) {
        const waiting = old.pending ? ' It still waits for a confirmation, which ends with this.' : '';
        const change = old.value === null
            ? `No reading was accepted yet. It starts at ${value} ${old.unit}.`
            : (old.value === value ? `${value} ${old.unit} is stored already. Set it again?` : `Change ${old.value} to ${value} ${old.unit}?`) + waiting;
        const unseen = untouched ? ' This is exactly what the camera read, and it can misread a digit. Set it only if every digit is right.' : '';
        return `${change} The next reading is checked against the new value.${unseen}`;
    }

    /** Is applied after a running reading, and only then does the server answer; onWait is called if that takes long. */
    async function post(url, options, onWait) {
        const waiting = setTimeout(onWait, 1000);
        try {
            const response = await fetch(url, { method: 'POST', ...options });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                // applied: the change is used, but could not be stored
                throw Object.assign(new Error(data.message || `Status ${response.status}`), { applied: data.applied === true });
            }
            return data;
        } finally {
            clearTimeout(waiting);
        }
    }

    const send = (value, onWait) => post('/api/set-value', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ value: Number(value) }),
    }, onWait);

    window.wmMeterValue = { LIMITS, HINTS, accepted, question, post, send };
})();
