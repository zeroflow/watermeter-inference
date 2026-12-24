// Login and setup pages: block a second submit. A double click would otherwise book a second login attempt and can
// show "too many attempts" for a login that worked.
(function () {
    const form = document.querySelector('form.auth-form');
    const button = form && form.querySelector('button[type="submit"]');
    if (!button) return;

    form.addEventListener('submit', function () { button.disabled = true; });
    // The back button can restore the page with the button still disabled.
    window.addEventListener('pageshow', function () { button.disabled = false; });
})();
