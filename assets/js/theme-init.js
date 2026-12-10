/* Applies the saved theme before first paint (loaded synchronously in <head>,
   without defer) so pages never flash the wrong theme. Kept as an external file
   because the strict CSP forbids inline scripts. */
(function () {
  "use strict";
  try {
    var saved = window.localStorage.getItem("titaniumos-theme");
    if (saved === "dark" || saved === "light") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (_) {
    // Storage blocked by browser policy: fall back to prefers-color-scheme.
  }
})();
