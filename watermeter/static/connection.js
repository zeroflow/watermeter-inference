/*
 * Shows on every page when the server cannot be reached and when it was updated.
 *
 * Polls /health, which needs no login. An expired session is therefore never reported as a lost connection; auth.js
 * and htmx lead to the login page with the next request of the page itself.
 *
 * Plain ES5, no dependencies, no build step.
 */
(function () {
    'use strict';

    if (window.__wmConnection) return;
    window.__wmConnection = true;

    var INTERVAL_MS = 15000;
    var TIMEOUT_MS = 5000;
    var FAILURES_BEFORE_BANNER = 3;

    var pageBuild = document.currentScript.getAttribute('data-build');
    var failures = 0;
    var timer = null;
    var running = 0; // number of the current check; answers to older ones are ignored

    function banner(id, look, text, action) {
        var el = document.getElementById(id);
        if (el || !document.body) return;
        el = document.createElement('div');
        el.id = id;
        el.className = 'wm-status ' + look;
        el.setAttribute('role', 'status');
        var label = document.createElement('span');
        label.textContent = text;
        el.appendChild(label);
        if (action) el.appendChild(action);
        var holder = document.querySelector('.wm-banners');
        if (!holder) {
            holder = document.createElement('div');
            holder.className = 'wm-banners';
            document.body.appendChild(holder);
        }
        holder.appendChild(el);
    }

    function removeBanner(id) {
        var el = document.getElementById(id);
        if (el) el.parentNode.removeChild(el);
    }

    function onUpdate(build) {
        // The dashboard holds no unsaved input outside its dialogs. Reload once per build: a cached page must not loop.
        if (document.documentElement.hasAttribute('data-auto-reload')) {
            if (document.querySelector('dialog[open]')) return; // somebody is typing: the next check comes soon
            var key = 'wm-reloaded-for';
            var done = null;
            try {
                done = sessionStorage.getItem(key);
                sessionStorage.setItem(key, build);
            } catch (e) {
                done = build;
            }
            if (done !== build) {
                window.location.reload();
                return;
            }
        }
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'wm-btn';
        button.textContent = 'Reload';
        button.addEventListener('click', function () {
            window.location.reload();
        });
        banner('update-banner', 'check', 'The app was updated. Save your changes, then reload.', button);
    }

    /** Home hides its status while the connection is lost: what it says may no longer be true. */
    function setLost(lost) {
        var root = document.documentElement;
        if (root.hasAttribute('data-connection-lost') === lost) return;
        if (lost) root.setAttribute('data-connection-lost', '');
        else root.removeAttribute('data-connection-lost');
        document.dispatchEvent(new Event(lost ? 'wm:connection-lost' : 'wm:connection-back'));
    }

    function onAnswer(data) {
        failures = 0;
        removeBanner('connection-banner');
        setLost(false);
        if (data && data.build && pageBuild && data.build !== pageBuild) onUpdate(data.build);
    }

    function onFailure() {
        failures += 1;
        if (failures >= FAILURES_BEFORE_BANNER) {
            banner('connection-banner', 'fault', 'Connection lost. The page shows old data until the server answers again.');
            setLost(true);
        }
    }

    function schedule() {
        clearTimeout(timer);
        timer = document.hidden ? null : setTimeout(check, INTERVAL_MS);
    }

    function check() {
        var id = ++running;
        var controller = typeof AbortController === 'function' ? new AbortController() : null;
        var timeout = setTimeout(function () {
            if (controller) controller.abort();
        }, TIMEOUT_MS);

        function finish(handler, value) {
            clearTimeout(timeout);
            if (id !== running) return;
            handler(value);
            schedule();
        }

        fetch('/health', { cache: 'no-store', signal: controller ? controller.signal : undefined })
            .then(function (response) {
                if (!response.ok) throw new Error('HTTP ' + response.status);
                return response.json();
            })
            .then(
                function (data) {
                    finish(onAnswer, data);
                },
                function () {
                    finish(onFailure);
                }
            );
    }

    document.addEventListener('visibilitychange', function () {
        if (document.hidden) {
            // Requests of a sleeping phone fail without meaning anything.
            running += 1;
            clearTimeout(timer);
            return;
        }
        failures = 0;
        check();
    });

    schedule();
})();
