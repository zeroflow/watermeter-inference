'use strict';
// Behavior check for watermeter/static/label.js: which image gets which label, undo, skip and failures.
// Usage: node label_check.js <path to label.js>, with the ids of the page in the environment variable IDS

const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const source = fs.readFileSync(process.argv[2], 'utf8');
const ids = process.env.IDS.split(',');
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
const typeOf = (name) => (name.startsWith('d') ? 'digits' : 'arrows');

/** The server: `waiting` images come in this order. gate() holds back answers until release(). */
class Server {
    constructor(waiting) {
        this.waiting = [...waiting];
        this.labels = []; // [name, label]
        this.fail = {}; // path -> function that answers instead
        this.held = null;
        this.requests = 0;
        this.fetch = async (url, options = {}) => {
            this.requests += 1;
            const [path, query] = url.split('?');
            const body = options.body && JSON.parse(options.body);
            if (this.held) await new Promise((resolve) => this.held.push(resolve));
            const fail = this.fail[path];
            const [status, data] = fail ? fail(body) : this.answer(path, new URLSearchParams(query), body);
            return { ok: status < 400, status, json: async () => data };
        };
    }

    answer(path, query, body) {
        const step = (label) => {
            const name = body.filename;
            if (!this.waiting.includes(name)) return [404, { success: false, message: 'gone' }];
            this.waiting = this.waiting.filter((other) => other !== name);
            this.labels.push([name, label]);
            return [200, { success: true, undo: { type: typeOf(name), name, label } }];
        };
        if (path.endsWith('/submit')) return step(body.label);
        if (path.endsWith('/delete')) return step(null);
        if (path.endsWith('/undo')) {
            this.waiting.push(body.name);
            this.labels.pop();
            return [200, { success: true }];
        }
        const exclude = query.getAll('exclude');
        const late = [...new Set([...exclude].reverse())].reverse().filter((name) => this.waiting.includes(name));
        const order = [...this.waiting.filter((name) => !exclude.includes(name)), ...late];
        const name = query.get('filename') || order[0];
        if (!name) return [200, { has_images: false }];
        const count = (type) => this.waiting.filter((other) => typeOf(other) === type).length;
        const hint = /_label=(.+)/.exec(name);
        return [200, {
            has_images: true, filename: name, model_type: typeOf(name), image_base64: name, label_hint: hint && hint[1],
            next_image_base64: typeOf(name) === 'arrows' ? 'helper' : undefined,
            remaining: { digits: count('digits'), arrows: count('arrows') },
        }];
    }

    hold() { this.held = []; }

    release() {
        const held = this.held;
        this.held = null;
        held.forEach((resolve) => resolve());
    }
}

async function open(server, { stored = {}, start = true } = {}) {
    let now = 0;
    const listeners = {};
    const elements = {};
    const document = { hidden: false, activeElement: null };
    const makeElement = (id) => ({
        id, textContent: '', hidden: false, disabled: false, dataset: {}, attributes: {}, listeners: {},
        addEventListener(name, listener) { this.listeners[name] = listener; },
        setAttribute(name, value) { this.attributes[name] = value; },
        removeAttribute(name) { delete this.attributes[name]; },
        closest(selector) {
            if (selector === '[hidden]') return this.hidden ? this : null;
            if (selector === '.label-page') return this;
            return selector.split(', ').includes(this.tag) ? this : null;
        },
        focus() { document.activeElement = this; },
        async decode() { if (this.src.includes('broken')) throw new Error('broken'); },
    });
    ids.forEach((id) => { elements[id] = makeElement(id); });
    const panel = makeElement('panel');
    Object.assign(document, {
        getElementById: (id) => elements[id],
        querySelector: (selector) => (selector === '.label-panel' ? panel : page.dialog),
        addEventListener(name, listener) { listeners[name] = listener; },
    });
    const page = {
        elements, document, stored, dialog: null,
        text: (id) => elements[id].textContent,
        image: () => (elements['label-images'].hidden ? null : elements['current-image'].src.split(',')[1]),
        counts: () => [elements['remaining-digits'].textContent, elements['remaining-arrows'].textContent],
        wait(ms) { now += ms; },
        key(key, options = {}) {
            const target = Object.assign(makeElement(''), { tag: options.tag });
            const evt = {
                key, target, timeStamp: now, repeat: false, prevented: false,
                preventDefault() { this.prevented = true; }, ...options,
            };
            listeners.keydown(evt);
            return evt;
        },
        down() { listeners.pointerdown({ timeStamp: now }); },
        up(key) {
            const button = Object.assign(makeElement(key === 'enter' ? 'label-hint' : ''), { tag: 'button' });
            button.dataset.key = key;
            panel.listeners.click({ target: button, timeStamp: now });
        },
        fire(name) { listeners[name](); },
        click(id) { elements[id].listeners.click(); },
        /** Wait until the image was seen, press the keys and wait for the next image. */
        async type(...keys) {
            now += 1000;
            keys.forEach((key) => page.key(key));
            await settle();
        },
    };
    vm.runInContext(source, vm.createContext({
        document, console, setTimeout, clearTimeout, AbortController, URLSearchParams,
        performance: { now: () => now },
        fetch: server.fetch,
        sessionStorage: {
            getItem: (key) => (key in stored ? stored[key] : null),
            setItem(key, value) { stored[key] = value; },
            removeItem(key) { delete stored[key]; },
        },
    }));
    if (start) await settle();
    return page;
}

const checks = {
    async 'digits, NAN and dials are saved for the image on show'() {
        const server = new Server(['d1', 'd2', 'a1', 'a2', 'a3']);
        const page = await open(server);
        assert.deepStrictEqual([page.image(), ...page.counts()], ['d1', 2, 3]);
        assert.strictEqual(page.elements['next-image-container'].hidden, true);
        await page.type('7');
        assert.deepStrictEqual([page.image(), ...page.counts()], ['d2', 1, 3]);
        await page.type('.', 'x', 'Backspace', 'N');
        assert.strictEqual(page.image(), 'a1');
        assert.strictEqual(page.elements['next-image-container'].hidden, false);
        await page.type('3');
        assert.deepStrictEqual([page.image(), page.text('entry')], ['a1', '3.']);
        await page.type(',', 'n', '7');
        await page.type('0', '0');
        await page.type('9', '.', '9');
        assert.deepStrictEqual(server.labels, [['d1', '7'], ['d2', 'NAN'], ['a1', '3.7'], ['a2', '0.0'], ['a3', '9.9']]);
        assert.strictEqual(page.elements['no-images'].hidden, false);
        assert.deepStrictEqual(page.counts(), [0, 0]);
    },
    async 'Backspace clears the first digit and saves nothing'() {
        const server = new Server(['a1']);
        const page = await open(server);
        await page.type('3', 'Backspace');
        assert.deepStrictEqual([page.text('entry'), server.labels.length], ['', 0]);
        await page.type('4', '2');
        assert.deepStrictEqual(server.labels, [['a1', '4.2']]);
    },
    async 'keys that are not meant for the page do nothing'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        page.wait(1000);
        for (const modifier of ['ctrlKey', 'altKey', 'metaKey', 'repeat', 'isComposing', 'defaultPrevented']) {
            for (const key of ['7', 'd', 's', 'u']) page.key(key, { [modifier]: true });
        }
        for (const tag of ['input', 'textarea', 'select', '[contenteditable]', 'dialog']) page.key('7', { tag });
        page.dialog = {};
        page.key('d');
        page.dialog = null;
        assert.strictEqual(page.key('c').prevented, false);
        await settle();
        assert.deepStrictEqual([page.image(), server.labels.length], ['d1', 0]);
    },
    async 'input while saving or loading is dropped'() {
        const server = new Server(['d1', 'd2', 'd3']);
        const page = await open(server);
        server.hold();
        await page.type('7', '8', 's', 'd');
        page.wait(5000);
        page.key('9');
        server.release();
        await settle();
        assert.deepStrictEqual([server.labels, page.image()], [[['d1', '7']], 'd2']);
    },
    async 'a slow preload does not let a key through either'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server, { start: false });
        page.key('5');
        await settle();
        assert.deepStrictEqual([server.labels.length, page.image()], [0, 'd1']);
    },
    async 'a double tap labels one image'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        await page.type('7');
        page.wait(120);
        page.key('7');
        page.down();
        page.up('7');
        await settle();
        assert.deepStrictEqual([server.labels, page.image()], [[['d1', '7']], 'd2']);
        page.wait(200);
        page.key('8');
        await settle();
        assert.strictEqual(server.labels.length, 2);
    },
    async 'a button counts from when it was pressed down'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        page.wait(1000);
        page.key('7');
        page.down(); // d1 is still on show
        await settle();
        page.wait(600);
        page.up('8');
        await settle();
        assert.deepStrictEqual([server.labels, page.image()], [[['d1', '7']], 'd2']);
        page.up('8'); // a screen reader clicks without pressing down
        await settle();
        assert.deepStrictEqual(server.labels[1], ['d2', '8']);
    },
    async 'Enter uses a suggestion, or presses the focused button'() {
        const server = new Server(['d1_label=5', 'd2', 'd3_label=NAN', 'd4_label=12', 'a1_label=4', 'a2_label=x']);
        const page = await open(server);
        assert.deepStrictEqual([page.text('label-hint-value'), page.elements['label-hint'].hidden], ['5', false]);
        page.wait(1000);
        assert.strictEqual(page.key('Enter', { tag: 'button' }).prevented, false);
        assert.strictEqual(page.key('Enter', { tag: 'button', repeat: true }).prevented, true);
        page.up('none'); // the click that the browser adds
        await page.type('Enter');
        assert.deepStrictEqual([page.image(), page.elements['label-hint'].hidden], ['d2', true]);
        await page.type('Enter');
        assert.strictEqual(page.image(), 'd2');
        await page.type('1');
        page.wait(1000);
        page.up('enter');
        await settle();
        assert.deepStrictEqual([page.image(), page.elements['label-hint'].hidden], ['d4_label=12', true]);
        await page.type('2');
        await page.type('Enter');
        assert.deepStrictEqual(server.labels.map((entry) => entry[1]), ['5', '1', 'NAN', '2', '4.0']);
        assert.strictEqual(page.elements['label-hint'].hidden, true);
    },
    async 'undo shows the image again and then goes on where the user was'() {
        const server = new Server(['d1', 'd2', 'd3']);
        const page = await open(server);
        assert.strictEqual(page.elements.undo.disabled, true);
        await page.type('7');
        assert.strictEqual(page.elements.undo.disabled, false);
        server.waiting.reverse(); // the server would continue with d3
        page.key('u'); // at once, without waiting for the guard
        await settle();
        assert.deepStrictEqual([page.image(), ...page.counts(), server.labels.length], ['d1', 3, 0, 0]);
        assert.strictEqual(page.elements.undo.disabled, true);
        const before = server.requests;
        await page.type('u');
        assert.strictEqual(server.requests, before);
        await page.type('1');
        assert.deepStrictEqual([page.image(), server.labels], ['d2', [['d1', '1']]]);
        await page.type('d');
        assert.deepStrictEqual([page.image(), ...page.counts()], ['d3', 1, 0]);
        await page.type('4');
        assert.strictEqual(page.image(), null);
        await page.type('u');
        assert.deepStrictEqual([page.image(), ...page.counts()], ['d3', 1, 0]);
    },
    async 'undo survives a reload'() {
        const server = new Server(['d1', 'd2']);
        const stored = {};
        await (await open(server, { stored })).type('7');
        const page = await open(server, { stored });
        assert.strictEqual(page.elements.undo.disabled, false);
        await page.type('u');
        assert.deepStrictEqual([page.image(), Object.keys(stored).length], ['d1', 0]);
    },
    async 'an undo that is no longer possible changes nothing'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        await page.type('7');
        server.fail['/api/label/undo'] = () => [409, { success: false, message: 'Changed in the meantime' }];
        await page.type('u');
        assert.deepStrictEqual([page.image(), page.text('message')], ['d2', 'Changed in the meantime']);
        assert.strictEqual(page.elements.undo.disabled, true);
        await page.type('8');
        assert.deepStrictEqual([server.labels[1], page.text('message')], [['d2', '8'], '']);
    },
    async 'skipped images come after the others'() {
        const server = new Server(['d1', 'd2', 'a1']);
        const page = await open(server);
        const seen = [];
        for (let i = 0; i < 4; i += 1) {
            seen.push(page.image());
            await page.type('s');
        }
        assert.deepStrictEqual([seen, server.labels.length], [['d1', 'd2', 'a1', 'd1'], 0]);
        assert.strictEqual(page.image(), 'd2');
        server.waiting.push('d9'); // new images go before skipped ones, although the next one is already loaded
        await page.type('s');
        assert.strictEqual(page.image(), 'd9');
    },
    async 'skipping the only image says so'() {
        const page = await open(new Server(['d1']));
        await page.type('s');
        assert.deepStrictEqual([page.image(), page.text('last-step')], ['d1', 'No other image is waiting.']);
    },
    async 'without an answer the image stays, and the retry tells what happened'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        const lost = (body) => {
            server.answer('/submit', null, body);
            throw new TypeError('network');
        };
        server.fail['/api/label/submit'] = lost;
        await page.type('7');
        assert.strictEqual(page.image(), 'd1');
        assert.match(page.text('message'), /did not answer/);
        delete server.fail['/api/label/submit'];
        await page.type('8');
        assert.deepStrictEqual([page.image(), server.labels], ['d2', [['d1', '7']]]);
        assert.match(page.text('message'), /worked after all: Saved as 7/);
    },
    async 'a refused label keeps the image'() {
        const server = new Server(['a1']);
        const page = await open(server);
        server.fail['/api/label/submit'] = () => [500, { success: false, message: 'Disk full.' }];
        await page.type('1', '2');
        assert.deepStrictEqual([page.image(), page.text('entry')], ['a1', '']);
        assert.match(page.text('message'), /Nothing was saved. Disk full/);
    },
    async 'an image that was labelled elsewhere is passed over'() {
        const server = new Server(['d1', 'd2', 'd3']);
        const page = await open(server);
        server.waiting = ['d3'];
        await page.type('7');
        assert.match(page.text('message'), /elsewhere/);
        assert.strictEqual(page.image(), 'd2'); // loaded before; the server refuses it as well
        await page.type('8');
        assert.deepStrictEqual([page.image(), server.labels], ['d3', []]);
    },
    async 'after a failed load nothing can be labelled, and it can be tried again'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        server.fail['/api/label/next-image'] = () => { throw new TypeError('network'); };
        await page.type('7'); // d2 is loaded already
        await page.type('8'); // nothing is loaded
        assert.strictEqual(page.elements['load-failed'].hidden, false);
        await page.type('9', 'd', 's');
        assert.strictEqual(server.labels.length, 2);
        delete server.fail['/api/label/next-image'];
        server.waiting.push('d3');
        page.click('try-again');
        await settle();
        assert.strictEqual(page.image(), 'd3');
    },
    async 'an expired session saves nothing and shows no error'() {
        const server = new Server(['d1', 'd2']);
        const page = await open(server);
        server.fail['/api/label/submit'] = () => [401, {}];
        await page.type('7');
        await page.type('8');
        assert.deepStrictEqual([page.image(), page.text('message'), server.labels.length], ['d1', '', 0]);
    },
    async 'a broken image can be deleted but not labelled'() {
        const server = new Server(['d_broken_label=5', 'd2']);
        const page = await open(server);
        assert.deepStrictEqual(
            [page.elements['image-broken'].hidden, page.elements['label-hint'].hidden], [false, true]);
        await page.type('7', 'Enter');
        assert.strictEqual(server.labels.length, 0);
        await page.type('d');
        assert.deepStrictEqual([page.image(), page.elements['image-broken'].hidden], ['d2', true]);
    },
    async 'new images are found when the user returns'() {
        const server = new Server([]);
        const page = await open(server);
        server.waiting = ['d1', 'd2'];
        page.fire('visibilitychange');
        await settle();
        assert.deepStrictEqual([page.image(), ...page.counts()], ['d1', 2, 0]);
        server.waiting.push('a1');
        page.fire('visibilitychange');
        await settle();
        assert.deepStrictEqual(page.counts(), [2, 1]);
    },
    async 'the focus is not lost with a disabled button'() {
        const page = await open(new Server(['d1', 'd2']));
        await page.type('7');
        page.elements.undo.focus();
        await page.type('u');
        assert.strictEqual(page.document.activeElement.id, 'label-view');
    },
};

(async () => {
    for (const [name, check] of Object.entries(checks)) {
        try {
            await check();
        } catch (error) {
            console.error('FAILED: ' + name);
            throw error;
        }
    }
    console.log('label page: all checks passed');
    process.exit(0);
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
