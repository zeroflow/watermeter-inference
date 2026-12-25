'use strict';
// A page with just enough DOM for the checks of training.js and explore.js. Elements are created on first use by id.

const fs = require('fs');
const path = require('path');
const vm = require('vm');

class Element {
    constructor(tag) {
        Object.assign(this, { tag, id: '', className: '', style: {}, dataset: {}, attributes: {}, children: [], hidden: false, disabled: false, value: '' });
        this.classList = { add: (name) => { this.className += ' ' + name; } };
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    set textContent(text) { this.children = text === '' ? [] : [String(text)]; }
    get textContent() { return this.children.map((node) => (typeof node === 'string' ? node : node.textContent)).join(''); }
    hasChildNodes() { return this.children.length > 0; }
    setAttribute(name, value) { this.attributes[name] = value; }
    contains() { return false; }
    addEventListener() {}
    focus() {}
    all(tag) { return this.children.flatMap((node) => (typeof node === 'string' ? [] : [...(node.tag === tag ? [node] : []), ...node.all(tag)])); }
    querySelectorAll() { return []; }
}

/** Runs the scripts of a page. selected: what document.querySelector finds, by selector. */
exports.load = (files, { selected = {}, selectedAll = {}, ...globals } = {}) => {
    const elements = {};
    const context = vm.createContext({
        console, setTimeout: () => 0, clearTimeout() {}, AbortController, confirm: () => true, ...globals,
        localStorage: { getItem: () => null, setItem() {} },
        document: {
            getElementById: (id) => (elements[id] = elements[id] || Object.assign(new Element('div'), { id })),
            createElement: (tag) => new Element(tag),
            querySelector: (selector) => selected[selector] || null,
            querySelectorAll: (selector) => selectedAll[selector] || [],
            addEventListener() {},
        },
    });
    context.window = context;
    const folder = path.join(__dirname, '../../../watermeter/static');
    ['number.js', 'time.js', 'training-common.js', 'training-view.js', ...files].forEach((file) => {
        vm.runInContext(fs.readFileSync(path.join(folder, file), 'utf8'), context, { filename: file });
    });
    return { byId: context.document.getElementById, run: (code) => vm.runInContext(code, context) };
};
