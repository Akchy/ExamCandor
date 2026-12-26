"use strict";
// Keep the progress up to date while an exam is being checked. The page itself is not reloaded, so nothing typed is lost.
setInterval(async () => {
  const old = [...document.querySelectorAll(".live")];   // one in each tab that shows it
  if (!old[0]?.dataset.live) return;
  const res = await fetch(old[0].dataset.from).catch(() => null);
  if (!res?.ok || res.redirected) return;
  const page = new DOMParser().parseFromString(await res.text(), "text/html").querySelector(".live");
  if (!page) return;
  for (const o of old) o.replaceWith(page.cloneNode(true));
  // When it ends, the buttons and the numbers per student change. Never throw away something being typed for that.
  const typed = [...document.querySelectorAll("textarea, input")].some(e => e.value !== e.defaultValue || e.checked !== e.defaultChecked)
    || [...document.querySelectorAll("option")].some(o => o.selected !== o.defaultSelected && o.parentNode.selectedIndex > 0)
    || document.querySelector("#picker[data-changed]") || document.querySelector("dialog");
  if (!page.dataset.live && !typed) location.reload();
}, 5000);
