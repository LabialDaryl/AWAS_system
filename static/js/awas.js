/*
 * AWAS page behaviour. Every page works without this script; it only adds
 * conveniences. The <html> element gets class "js" in base.html when scripts run.
 */
(function () {
  'use strict';

  function ready(fn) {
    if (document.readyState !== 'loading') { fn(); } else { document.addEventListener('DOMContentLoaded', fn); }
  }

  // Mobile header menu
  function initMenu() {
    var toggle = document.querySelector('[data-aw-menu-toggle]');
    var nav = document.getElementById('aw-nav');
    if (!toggle || !nav) { return; }
    toggle.addEventListener('click', function () {
      var open = nav.classList.toggle('is-open');
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  // Side menu (customer and staff areas) collapses on small screens
  function initSideMenu() {
    document.querySelectorAll('[data-aw-side-toggle]').forEach(function (btn) {
      var side = document.getElementById(btn.getAttribute('aria-controls'));
      if (!side) { return; }
      side.setAttribute('data-collapsed', 'true');
      btn.addEventListener('click', function () {
        var collapsed = side.getAttribute('data-collapsed') === 'true';
        side.setAttribute('data-collapsed', collapsed ? 'false' : 'true');
        btn.setAttribute('aria-expanded', collapsed ? 'true' : 'false');
      });
    });
  }

  // Messages stay until the person closes them (no auto-hide: some people read slowly)
  function initFlashes() {
    document.querySelectorAll('[data-aw-dismiss]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var box = btn.closest('.aw-flash');
        if (box) { box.remove(); }
      });
    });
  }

  // Stop double submits (e.g. tapping "Pay" twice on a slow connection)
  function initSubmitOnce() {
    document.querySelectorAll('form').forEach(function (form) {
      if (form.hasAttribute('data-aw-allow-resubmit')) { return; }
      form.addEventListener('submit', function (event) {
        if (form.getAttribute('data-aw-submitting') === 'true') { event.preventDefault(); return; }
        form.setAttribute('data-aw-submitting', 'true');
        var btn = form.querySelector('button[type=submit], button:not([type])');
        if (btn) {
          btn.classList.add('is-busy');
          btn.setAttribute('aria-disabled', 'true');
          if (btn.dataset.busyText) { btn.textContent = btn.dataset.busyText; }
        }
        // If the browser comes back to this page, allow sending again
        window.addEventListener('pageshow', function () { form.removeAttribute('data-aw-submitting'); });
      });
    });
  }

  // "Show" / "Hide" password buttons
  function initPasswordToggles() {
    document.querySelectorAll('[data-aw-show-password]').forEach(function (btn) {
      var input = document.getElementById(btn.getAttribute('data-aw-show-password'));
      if (!input) { return; }
      btn.hidden = false;
      btn.addEventListener('click', function () {
        var show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        btn.textContent = show ? 'Hide' : 'Show';
        btn.setAttribute('aria-pressed', show ? 'true' : 'false');
      });
    });
  }

  // Multi-step form: one group of questions at a time. Without JS all steps show.
  function initWizard() {
    var form = document.querySelector('[data-aw-wizard]');
    if (!form) { return; }
    var steps = Array.prototype.slice.call(form.querySelectorAll('.aw-wizard-step'));
    if (steps.length < 2) { return; }
    var current = 0;
    // Open the first step that has an error, if the server returned errors
    steps.forEach(function (step, i) { if (current === 0 && step.querySelector('.aw-field-error')) { current = i; } });

    function show(i) {
      steps.forEach(function (step, n) { step.hidden = n !== i; });
      current = i;
      var heading = steps[i].querySelector('h1, h2, legend');
      if (heading) { heading.setAttribute('tabindex', '-1'); heading.focus(); }
    }

    function stepIsValid(step) {
      var fields = step.querySelectorAll('input, select, textarea');
      for (var k = 0; k < fields.length; k++) {
        if (!fields[k].checkValidity()) { fields[k].reportValidity(); return false; }
      }
      return true;
    }

    form.querySelectorAll('[data-aw-next]').forEach(function (btn) {
      btn.addEventListener('click', function () { if (stepIsValid(steps[current])) { show(current + 1); } });
    });
    form.querySelectorAll('[data-aw-prev]').forEach(function (btn) {
      btn.addEventListener('click', function (event) { event.preventDefault(); show(current - 1); });
    });
    steps.forEach(function (step, n) { step.hidden = n !== current; });

    // Links in the error summary open the step that holds the field
    document.querySelectorAll('.aw-error-summary a[href^="#"]').forEach(function (link) {
      link.addEventListener('click', function (event) {
        var target = document.getElementById(link.getAttribute('href').slice(1));
        if (!target) { return; }
        var step = target.closest('.aw-wizard-step');
        if (step) {
          event.preventDefault();
          steps.forEach(function (s, n) { s.hidden = s !== step; if (s === step) { current = n; } });
          target.focus();
        }
      });
    });
  }

  // Move keyboard and screen-reader focus to the error summary when a form comes back with errors
  function initErrorSummary() {
    var summary = document.querySelector('.aw-error-summary');
    if (summary) { summary.setAttribute('tabindex', '-1'); summary.focus(); }
  }

  // Bill estimator on the landing page
  function initEstimator() {
    var box = document.querySelector('[data-aw-estimator]');
    if (!box) { return; }
    var input = box.querySelector('input');
    var out = box.querySelector('[data-aw-estimate]');
    var how = box.querySelector('[data-aw-estimate-how]');
    var minM3 = parseFloat(box.dataset.minM3);
    var minCharge = parseFloat(box.dataset.minCharge);
    var rate = parseFloat(box.dataset.rate);
    function peso(n) { return '\u20B1' + n.toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
    function update() {
      var used = parseFloat(input.value);
      if (isNaN(used) || used < 0) { out.textContent = '\u2014'; how.textContent = 'Enter the cubic meters on your bill or meter.'; return; }
      var extra = Math.max(0, used - minM3);
      out.textContent = peso(minCharge + extra * rate);
      how.textContent = extra > 0
        ? peso(minCharge) + ' minimum + ' + extra.toLocaleString('en-PH') + ' m\u00B3 \u00D7 ' + peso(rate)
        : 'Minimum charge covers up to ' + minM3 + ' m\u00B3';
    }
    input.addEventListener('input', update);
    update();
  }

  ready(function () {
    initMenu();
    initSideMenu();
    initFlashes();
    initSubmitOnce();
    initPasswordToggles();
    initWizard();
    initErrorSummary();
    initEstimator();
  });
})();
