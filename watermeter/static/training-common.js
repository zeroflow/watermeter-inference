/* Helpers of the Training and Explore pages: elements, requests and the message in the corner. */
'use strict';

const byId = (id) => document.getElementById(id);

/** A new element. Properties are set as they are, data and attr as objects. Text is never read as HTML. */
function el(tag, properties, ...children) {
    const { data, attr, ...rest } = properties || {};
    const element = Object.assign(document.createElement(tag), rest);
    Object.assign(element.dataset, data);
    Object.entries(attr || {}).forEach(([name, value]) => element.setAttribute(name, value));
    element.append(...children.filter((child) => child !== null && child !== undefined && child !== ''));
    return element;
}

/** The reason in a refused answer. FastAPI puts it in detail, as a text or as a list of invalid fields. */
function problemOf(data, status) {
    const detail = data && data.detail;
    if (data && data.message) return data.message;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length && detail[0].msg) return detail[0].msg;
    return 'The server refused it (status ' + status + ').';
}

/** Sends a request and never throws: { ok, status, data, problem }. status is 0 without an answer. */
async function api(url, options) {
    let response;
    try {
        response = await fetch(url, options);
    } catch (error) {
        return { ok: false, status: 0, data: null, problem: 'The server did not answer.' };
    }
    let data = null;
    try {
        data = await response.json();
    } catch (error) {} // no JSON, for example an error page of a proxy
    const ok = response.ok && data !== null && data.success !== false;
    return { ok, status: response.status, data, problem: ok ? '' : problemOf(data, response.status) };
}

function postJson(url, body) {
    return api(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    });
}

let messageTimer = null;

/** Shows a message in the corner. A problem stays longer. */
function showMessage(text, isProblem) {
    const message = byId('message');
    message.textContent = text;
    message.className = 'wm-status wm-toast' + (isProblem ? ' fault' : '');
    clearTimeout(messageTimer);
    messageTimer = setTimeout(() => { message.textContent = ''; }, isProblem ? 15000 : 5000);
}

/** Fills a status line that stays: title, text lines, and look '', 'check' or 'fault'. */
function showStatus(element, look, title, ...rest) {
    element.className = 'wm-status' + (look ? ' ' + look : '');
    element.replaceChildren(el('div', {}, el('b', { textContent: title }), ...rest.filter(Boolean).map((part) => (
        typeof part === 'string' ? el('p', { textContent: part }) : part
    ))));
}

/** Empties a status line. It stays in the page, so that its next text is announced. */
function clearStatus(element) {
    element.className = '';
    element.replaceChildren();
}

/** Disables a button. The answer enables it again and gives it back the focus, which a disabled button loses. */
function pauseButton(button) {
    const hadFocus = document.activeElement === button;
    button.disabled = true;
    return () => {
        button.disabled = false;
        if (hadFocus && (!document.activeElement || document.activeElement === document.body)) button.focus();
    };
}

/** Disables a button and shows what it is doing until the action has ended. */
async function whileBusy(button, label, action) {
    const text = button.textContent;
    const resume = pauseButton(button);
    button.textContent = label;
    try {
        await action();
    } finally {
        button.textContent = text;
        resume();
    }
}
