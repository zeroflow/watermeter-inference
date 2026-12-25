// Account page: theme of this browser, and the admin password through the JSON API.

// The key and its values are read by _theme.html on every page.
(function () {
    const section = document.getElementById('theme-section');
    if (!section) return;
    const current = document.documentElement.getAttribute('data-theme');
    section.querySelectorAll('input[name="theme"]').forEach(function (radio) {
        radio.checked = radio.value === current;
        radio.addEventListener('change', function () {
            document.documentElement.setAttribute('data-theme', radio.value);
            try {
                localStorage.setItem('theme', radio.value);
            } catch (e) {} // storage switched off in the browser: the choice holds for this page
        });
    });
    section.hidden = false; // the choice needs JavaScript
})();

(function () {
    const form = document.getElementById('change-password-form');
    const message = document.getElementById('account-message');
    if (!form || !message) return;

    function show(text, ok) {
        message.textContent = text;
        message.className = ok ? 'wm-status' : 'wm-status fault';
    }

    form.addEventListener('submit', async function (event) {
        event.preventDefault();
        const payload = {
            current: form.elements['current'].value,
            new: form.elements['new'].value,
            confirm: form.elements['confirm'].value,
        };
        try {
            const response = await fetch('/api/auth/password', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            let data = {};
            try {
                data = await response.json();
            } catch (e) {
                // Non-JSON body: fall through to the generic message below.
            }
            if (response.status === 429) {
                const wait = response.headers.get('Retry-After');
                show('Too many attempts, try again in ' + wait + ' s', false);
            } else if (response.ok && data.success) {
                show(data.message || 'Password changed.', true);
                form.reset();
            } else {
                show(data.message || 'Could not change the password (HTTP ' + response.status + ')', false);
            }
        } catch (err) {
            show('Request failed: ' + err.message, false);
        }
    });
})();
