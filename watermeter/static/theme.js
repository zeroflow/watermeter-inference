/*
 * Applies the theme chosen on the Account page. Loaded in the head without defer, before the styles: the browser waits
 * for it, so the wrong theme never flashes. A file and not inline, because the content security policy refuses that.
 */
(function() {
    var theme = null;
    try {
        theme = localStorage.getItem('theme');
    } catch (e) {} // storage switched off in the browser
    document.documentElement.setAttribute('data-theme', theme === 'light' || theme === 'dark' ? theme : 'auto');
})();
