"use strict";
{
  const root = document.documentElement, $ = id => document.getElementById(id);
  const keep = (key, value) => { try { localStorage.setItem(key, value); } catch { /* it works without */ } };

  const themes = ["auto", "light", "dark"], name = () => root.dataset.theme || "auto";
  const label = () => { if ($("themename")) $("themename").textContent = { auto: "Auto", light: "Light", dark: "Dark" }[name()]; };
  $("theme")?.addEventListener("click", () => {
    const next = themes[(themes.indexOf(name()) + 1) % 3];
    if (next === "auto") delete root.dataset.theme; else root.dataset.theme = next;
    keep("theme", next);
    label();
  });
  label();

  const button = $("menubutton");
  const said = () => button?.setAttribute("aria-expanded", root.dataset.menu === "open");
  button?.addEventListener("click", () => {
    root.dataset.menu = root.dataset.menu === "open" ? "closed" : "open";
    if (innerWidth >= 800) keep(root.dataset.page === "review" ? "menu-review" : "menu", root.dataset.menu);
    said();
  });
  said();

  // The steps of a new exam. The address remembers the step, and text that is being typed stays when another is opened.
  // steps.js changes the steps while the page is open, and then sends "steps".
  const show = event => {
    const tabs = [...document.querySelectorAll("[role=tab]")], open = tabs.find(t => t.hash === location.hash) || tabs[0];
    for (const t of tabs) {
      t.setAttribute("aria-selected", t === open);
      $(t.getAttribute("aria-controls")).hidden = t !== open;
    }
    if (tabs.length && event?.type === "hashchange") scrollTo(0, 0);
  };
  // The length of each part of a bar. The pages may not carry styles of their own.
  for (const p of document.querySelectorAll("[data-part]")) p.style.flexGrow = p.dataset.part;

  // What was just done is said once, not again after a reload. The line to undo it goes by itself, after 5 seconds (style.css).
  const once = document.querySelectorAll("[data-once]");
  if (once.length) history.replaceState(null, "", location.pathname + (/[?&]deleted=1(&|$)/.test(location.search) ? "?deleted=1" : ""));
  for (const x of once) if (x.matches(".said")) setTimeout(() => x.remove(), 6000);

  // Copy what is in a field, or in another element
  document.addEventListener("click", e => {
    const copy = e.target.closest("[data-copy]"), from = copy && $(copy.dataset.copy);
    if (!from) return;
    const said = ok => { copy.textContent = ok ? "Copied" : "Press Ctrl+C to copy"; };
    if (from.select) from.select(); else getSelection().selectAllChildren(from);
    navigator.clipboard ? navigator.clipboard.writeText(from.value ?? from.textContent).then(() => said(true), () => said(false)) : said(false);
  });

  addEventListener("hashchange", show);
  document.addEventListener("steps", show);
  show();
}
