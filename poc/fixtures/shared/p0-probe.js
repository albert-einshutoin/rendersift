/* P0 probe, loaded first in <head> by every fixture (identical for both engines).
 * - Collects uncaught errors into window.__p0Errors.
 * - window.__p0MarkReady(): the page's own "I am done" signal. The harness only uses it
 *   to score ready detection (native-ready capture vs. settled capture).
 * - Pages with data-p0-ready="load" are marked ready after load + fonts. */
(function () {
  var errors = (window.__p0Errors = []);
  window.addEventListener('error', function (e) {
    errors.push(String((e && e.message) || e) + (e && e.filename ? ' @' + e.filename + ':' + e.lineno : ''));
  });
  window.addEventListener('unhandledrejection', function (e) {
    errors.push('unhandledrejection: ' + String(e && e.reason));
  });
  window.__p0Ready = false;
  window.__p0MarkReady = function () {
    // Two frames so the DOM change is painted before we claim "done".
    var raf = window.requestAnimationFrame || function (f) { setTimeout(f, 16); };
    raf(function () { raf(function () { window.__p0Ready = true; }); });
  };
  function fontsReady() {
    return document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
  }
  window.__p0WhenLoaded = function () {
    return new Promise(function (res) {
      if (document.readyState === 'complete') res();
      else window.addEventListener('load', function () { res(); });
    }).then(fontsReady);
  };
  if (document.documentElement.getAttribute('data-p0-ready') === 'load') {
    window.__p0WhenLoaded().then(window.__p0MarkReady);
  }
})();
