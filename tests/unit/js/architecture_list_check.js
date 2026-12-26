'use strict';
// Behavior check for the list of architectures of watermeter/static/training.js.

const assert = require('assert');
const { load } = require('./fake_dom');

const entry = (name, group, text = 'A sentence.') => ({ name, group, facts: '7.8M parameters.', text });
const SUGGESTED = [entry('mobilenetv4_conv_small', 'Lightweight'), entry('repvgg_a0', 'Medium'), entry('resnet18', 'Medium')];
const settle = () => new Promise((resolve) => setImmediate(resolve));

/** A page with one field. answer: gets the query, or null for the suggestions, and returns [status, data]. */
async function page(answer) {
    const timers = [];
    const buttons = [{ disabled: true }, { disabled: true }];
    const view = load(['training.js'], {
        selectedAll: { '#matrix-groups button': buttons },
        setTimeout: (call, ms, ...args) => timers.push(() => call(...args)),
        fetch: async (url) => {
            const query = new URL(url, 'http://meter').searchParams.get('q');
            const [status, data] = await answer(query);
            return { ok: status < 400, status, json: async () => data };
        },
    });
    const field = view.byId('field');
    const listeners = {};
    field.addEventListener = (type, call) => { listeners[type] = call; };
    field.select = () => {};
    field.removeAttribute = (name) => { delete field.attributes[name]; };
    const list = view.byId('list');
    list.hidden = true;
    const all = (node) => node.children.flatMap((child) => (typeof child === 'string' ? [] : [child, ...all(child)]));
    list.querySelectorAll = () => all(list).filter((node) => {
        node.scrollIntoView = () => {};
        return node.attributes.role === 'option';
    });
    view.run(`picked = []; suggestionsLoaded = loadSuggestions();
        initCombobox(byId('field'), byId('list'), byId('status'), { onPick: (value) => picked.push(value), restingText: () => 'rest' });`);
    return {
        view, buttons, list, field, status: view.byId('status'),
        focus: () => listeners.focus(),
        type: (text) => { field.value = text; listeners.input(); },
        key: (key) => listeners.keydown({ key, preventDefault() {} }),
        leave: () => listeners.blur(),
        wait: async () => { timers.splice(0).forEach((call) => call()); await settle(); await settle(); },
        rows: () => list.querySelectorAll().map((node) => node.textContent),
        headings: () => all(list).filter((node) => node.className === 'heading').map((node) => node.textContent),
    };
}

(async () => {
    // Suggestions by group. A list that was opened too early is filled when they arrive
    let p = await page(() => [200, SUGGESTED]);
    p.focus();
    assert.deepStrictEqual(p.headings(), ['Loading the architectures']);
    await p.wait();
    assert.deepStrictEqual(p.headings(), ['Lightweight', 'Medium']);
    assert.strictEqual(p.rows()[1], 'RepVGG A0 repvgg_a0. 7.8M parameters.A sentence.'); // the name comes first
    assert.deepStrictEqual(p.buttons.map((button) => button.disabled), [false, false]);
    assert.strictEqual(p.status.textContent, '');

    // A search: suggestions first, none twice, no text is no empty line, the number is announced
    const found = [SUGGESTED[1], ...Array.from({ length: 120 }, (_, i) => entry('repvgg_x' + i, null, i ? 'Family.' : ''))];
    p = await page((query) => [200, query === null ? SUGGESTED : query === 'zzz' ? [] : found]);
    await p.wait();
    p.focus();
    p.type('r');
    assert.strictEqual(p.status.textContent, 'Type at least two characters');
    p.type('Rep-VGG');
    assert.deepStrictEqual([p.status.textContent, p.rows().length], ['Searching', 1]);
    await p.wait();
    assert.strictEqual(p.status.textContent, '121 architectures found');
    assert.deepStrictEqual(p.headings(), ['121 architectures found', 'Medium', 'Others']);
    assert.strictEqual(p.rows().length, 121);
    assert.strictEqual(p.rows()[1], 'RepVGG X0 repvgg_x0. 7.8M parameters.');
    p.key('ArrowDown');
    p.key('ArrowDown');
    assert.strictEqual(p.field.attributes['aria-activedescendant'], 'list-1');
    p.key('Enter');
    assert.deepStrictEqual([...p.view.run('picked')], ['repvgg_x0']);
    assert.deepStrictEqual([p.list.hidden, p.field.value, p.status.textContent], [true, 'rest', '']);

    p.focus();
    p.type('zzz');
    await p.wait();
    assert.deepStrictEqual([p.status.textContent, p.rows().length], ['No architecture found', 0]);

    // An answer to an older question, or after leaving the field, changes nothing
    p.type('repvgg');
    const late = p.wait();
    p.type('mobile');
    await late;
    assert.deepStrictEqual([p.status.textContent, p.rows().length], ['Searching', 1]);
    p.leave();
    await p.wait();
    assert.strictEqual(p.list.hidden, true);

    // Without the facts the suggestions stay, and the reason is shown
    p = await page((query) => (query === null ? [200, SUGGESTED] : [503, { success: false, message: 'The search is not available' }]));
    await p.wait();
    p.focus();
    p.type('repvgg');
    await p.wait();
    assert.deepStrictEqual([p.status.textContent, p.rows().length], ['The search is not available', 1]);

    // Without the suggestions no group can be added, but the search works, also for suggested ones
    p = await page((query) => (query === null ? [500, {}] : [200, [SUGGESTED[1]]]));
    await p.wait();
    p.focus();
    assert.ok(p.status.textContent.startsWith('The suggested architectures were not loaded.'), p.status.textContent);
    assert.deepStrictEqual(p.buttons.map((button) => button.disabled), [true, true]);
    p.type('repvgg');
    await p.wait();
    assert.strictEqual(p.rows().length, 1);

    // Names: what models are called must not get worse
    const names = {
        mobilenetv4_conv_small: 'MobileNetV4 Conv Small', hgnetv2_b0: 'HGNetV2 B0', efficientnet_lite0: 'EfficientNet-Lite0',
        mobilenetv4_conv_medium: 'MobileNetV4 Conv Medium', repvit_m1: 'RepViT M1', repvgg_a0: 'RepVGG A0', resnet18: 'ResNet-18',
        efficientnetv2_rw_t: 'EfficientNetV2-RW Tiny', convnext_nano: 'ConvNeXt Nano',
        mobilenetv3_small_100: 'MobileNetV3 Small', efficientnetv2_rw_s: 'EfficientNetV2-RW Small', resnext50_32x4d: 'ResNeXt-50 32×4d',
        convnextv2_tiny: 'ConvNeXt-V2 Tiny', efficientnetv2_rw_m: 'EfficientNetV2-RW Medium',
        repvgg_b1g4: 'RepVGG B1g4', resnet50: 'ResNet-50', shvit_s1: 'Shvit s1',
    };
    for (const [name, label] of Object.entries(names)) assert.strictEqual(p.view.run(`prettifyModelName('${name}')`), label);
    console.log('architecture list: all checks passed');
})().catch((error) => { console.error(error); process.exit(1); });
