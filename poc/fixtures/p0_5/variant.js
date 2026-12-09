/* P0.5 pair switch: ?v=after renders the changed version, anything else the original.
 * Runs synchronously in <head>, before first layout, on both engines. */
(function () {
  document.documentElement.className += /[?&]v=after(&|$)/.test(location.search) ? ' after' : ' before';
})();
