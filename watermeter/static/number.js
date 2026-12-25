/*
 * Decimal numbers typed by the user, for fields with type="text" inputmode="decimal".
 *
 * Point and comma are both decimal separators. Everything else is refused, including thousands separators: "1,234" is
 * 1.234, and "1.234,5" is an error instead of a guess.
 *
 * Plain ES5, no dependencies, no build step.
 */
(function () {
    'use strict';

    var DECIMAL = /^-?(\d+([.,]\d+)?|[.,]\d+)$/;

    /** The number, or null if the text is not one. */
    function parse(text) {
        var trimmed = String(text).trim();
        var value = DECIMAL.test(trimmed) ? Number(trimmed.replace(',', '.')) : NaN;
        return isFinite(value) ? value : null;
    }

    /** Marks a field and explains the problem below it; an empty message removes both. */
    function mark(input, message) {
        var id = input.id + '-error';
        var element = document.getElementById(id);
        // The field may already refer to a hint
        var described = (input.getAttribute('aria-describedby') || '').split(' ').filter(function (other) {
            return other && other !== id;
        });
        if (message) described.push(id);
        if (described.length) input.setAttribute('aria-describedby', described.join(' '));
        else input.removeAttribute('aria-describedby');
        if (!message) {
            input.removeAttribute('aria-invalid');
            if (element) element.parentNode.removeChild(element);
            return;
        }
        if (!element) {
            element = document.createElement('p');
            element.id = id;
            element.className = 'wm-error';
            input.insertAdjacentElement('afterend', element);
        }
        element.textContent = message;
        input.setAttribute('aria-invalid', 'true');
    }

    /**
     * The number in a field, or null after marking the field and explaining the problem below it: send nothing then.
     * The field needs an id. limits may contain min and max.
     */
    function read(input, limits) {
        var value = parse(input.value);
        var min = limits && limits.min;
        var max = limits && limits.max;
        var message = '';
        if (value === null) message = 'Enter a number such as 12.5 or 12,5, without thousands separators.';
        else if (min !== undefined && value < min) message = 'Enter a number of at least ' + min + '.';
        else if (max !== undefined && value > max) message = 'Enter a number of at most ' + max + '.';
        mark(input, message);
        return message ? null : value;
    }

    window.wmNumber = { parse: parse, read: read, mark: mark };
})();
