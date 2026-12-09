/* RenderSift P0.5 stabilizer. Evaluated as ONE expression, with the identical text on both
 * engines, after the app-ready marker and before the settle wait + capture. __RS_OPTS__ is
 * replaced by a JSON object of switches (all true = full stabilization):
 *   animations  CSS animations off (`animation: none`), so infinite spinners/marquees stop
 *   transitions CSS transitions off, so in-flight transitions jump to their end state
 *   waapi       cancel Web Animations (Element.animate); feature-detected: Servo 0.8 has no
 *               document.getAnimations, so this is a no-op there
 *   caret       hide the text caret and blur the focused element
 *   restyle     detach + re-insert every element that had a CSS animation running. Needed
 *               for Servo 0.8: after `animation: none` its computed animation-name is `none`
 *               but the element keeps the transform of the last animated frame (a spinner
 *               freezes at a random angle), until the element is restyled from scratch.
 *               Chromium already resets it, so this changes nothing visible there. Elements
 *               containing an iframe/video/canvas/object/embed are skipped (re-inserting
 *               would reload or clear them) and counted in `restyle_skipped`.
 * Not done, on purpose: prefers-reduced-motion emulation (Servo has no such media feature,
 * so it would only change Chromium) and clock freezing (no Servo equivalent of page.clock).
 * Returns a JSON string describing what it did. */
(function (OPTS) {
  'use strict';
  var animated = [];
  if (OPTS.restyle) {
    var all = document.querySelectorAll('*');
    for (var i = 0; i < all.length; i++) {
      var name = getComputedStyle(all[i]).animationName;
      if (name && name !== 'none') animated.push(all[i]);
    }
  }
  var rules = [];
  if (OPTS.animations) rules.push('animation: none !important');
  if (OPTS.transitions) rules.push('transition: none !important');
  if (OPTS.caret) rules.push('caret-color: transparent !important');
  if (rules.length) {
    var style = document.createElement('style');
    style.id = 'rs-stabilize';
    style.textContent = '*, *::before, *::after { ' + rules.join('; ') + '; scroll-behavior: auto !important; }';
    (document.head || document.documentElement).appendChild(style);
  }
  var cancelled = 0;
  var waapi = typeof document.getAnimations === 'function';
  if (OPTS.waapi && waapi) {
    document.getAnimations().forEach(function (a) { a.cancel(); cancelled++; });
  }
  var blurred = false;
  if (OPTS.caret && document.activeElement && document.activeElement !== document.body && document.activeElement.blur) {
    document.activeElement.blur();
    blurred = true;
  }
  var restyled = 0, skipped = 0;
  animated.forEach(function (el) {
    var parent = el.parentNode;
    if (!parent || el === document.documentElement || el === document.body) { skipped++; return; }
    if (el.querySelector('iframe, video, canvas, object, embed') || /^(IFRAME|VIDEO|CANVAS|OBJECT|EMBED)$/.test(el.tagName)) { skipped++; return; }
    parent.insertBefore(el, el.nextSibling);  // insertBefore on a connected node = detach + re-insert
    restyled++;
  });
  // Force a style + layout flush so the settle wait starts from the stabilized state.
  void (document.body || document.documentElement).getBoundingClientRect();
  return JSON.stringify({ rules: rules.length, waapi_supported: waapi, waapi_cancelled: cancelled, blurred: blurred,
                          restyled: restyled, restyle_skipped: skipped });
})(__RS_OPTS__)
