// Light / dark theme. Loaded as a normal (blocking) script in <head> so the right colours are on the page
// before anything is drawn: no white flash at night. The choice is remembered on this device only.
//   auto  (default) follows the phone or computer's own setting, and changes with it.
//   light / dark    the visitor's own pick, from the sun/moon button or the dashboard's Settings.
(function () {
  var KEY = "pf-theme", root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function pref() { try { var v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : "auto"; } catch (e) { return "auto"; } }
  function resolved(p) { return p === "auto" ? (media && media.matches ? "dark" : "light") : p; }
  function paint() {
    var p = pref(), t = resolved(p);
    root.setAttribute("data-theme", t);
    root.setAttribute("data-theme-pref", p);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", t === "dark" ? "#151417" : "#1e1d20");
    var btns = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < btns.length; i++) btns[i].setAttribute("aria-label", t === "dark" ? "Switch to light theme" : "Switch to dark theme");
    var picks = document.querySelectorAll("[data-theme-set]");
    for (var j = 0; j < picks.length; j++) picks[j].setAttribute("aria-pressed", String(picks[j].getAttribute("data-theme-set") === p));
  }
  function set(p) { try { if (p === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, p); } catch (e) { /* private mode: still switches for this page */ root.setAttribute("data-theme-mem", p); } paint(); }
  paint();
  if (media) { var onChange = function () { if (pref() === "auto") paint(); }; media.addEventListener ? media.addEventListener("change", onChange) : media.addListener(onChange); }
  document.addEventListener("click", function (e) {
    var t = e.target.closest && e.target.closest("[data-theme-toggle], [data-theme-set]");
    if (!t) return;
    if (t.hasAttribute("data-theme-set")) set(t.getAttribute("data-theme-set"));
    else set(root.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });
  // Buttons drawn later (the dashboard draws its header with JavaScript) get the right label too.
  document.addEventListener("DOMContentLoaded", paint);
  window.pfTheme = { paint: paint, set: set, pref: pref };
})();
