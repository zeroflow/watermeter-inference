/*
 * Shows <time datetime="..."> in the time zone of the browser, as in "24 Dec 2026, 16:13:58".
 *
 * The server writes the datetime with a zone offset and a readable fallback as text. A value without a time of day or
 * without a zone keeps that text, because its moment is unknown. Scripts use window.wmTime.format().
 *
 * Plain ES5, no dependencies, no build step.
 */
(function () {
    'use strict';

    var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    var WITH_ZONE = /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)$/;

    function two(number) {
        return (number < 10 ? '0' : '') + number;
    }

    /** The formatted time, or null if the text is not a time with a zone. */
    function format(iso) {
        if (!WITH_ZONE.test(iso)) return null;
        // Dates have milliseconds: engines differ in what they do with more digits
        var date = new Date(iso.replace(/(\.\d{3})\d+/, '$1'));
        if (isNaN(date.getTime())) return null;
        return date.getDate() + ' ' + MONTHS[date.getMonth()] + ' ' + date.getFullYear() + ', ' +
            two(date.getHours()) + ':' + two(date.getMinutes()) + ':' + two(date.getSeconds());
    }

    function update() {
        var elements = document.querySelectorAll('time[datetime]');
        for (var i = 0; i < elements.length; i++) {
            var text = format(elements[i].getAttribute('datetime'));
            if (text !== null && elements[i].textContent !== text) elements[i].textContent = text;
        }
    }

    window.wmTime = { format: format, update: update };
    document.addEventListener('DOMContentLoaded', update);
    document.addEventListener('htmx:afterSwap', update);
})();
