"use strict";
// Lists of folders on the server: Refresh asks for this page again and replaces only the list, so nothing typed is lost.
document.addEventListener("click", async e => {
  const link = e.target.closest("[data-refresh]");
  if (!link || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  if (link.classList.contains("turning")) return;
  link.classList.add("turning");
  document.getElementById("looked").textContent = "Looking…";
  const res = await fetch(link.href, { headers: { Accept: "text/html" } }).catch(() => null);
  const list = res?.ok && new DOMParser().parseFromString(await res.text(), "text/html").getElementById("folders");
  if (!list) {   // logged out, or this exam has recordings by now
    if (res) location.href = link.href;
    else { link.classList.remove("turning"); document.getElementById("looked").textContent = "The connection was lost. Try again."; }
    return;
  }
  document.getElementById("folders").replaceWith(document.adoptNode(list));
  document.getElementById("looked").textContent = "Looked just now";
  document.querySelector("[data-refresh]").focus();
});
document.addEventListener("input", e => {
  if (e.target.id !== "findprofessor") return;
  const words = e.target.value.toLowerCase().split(/\s+/);
  for (const l of document.querySelectorAll(".pickers label")) l.hidden = !words.every(w => l.textContent.toLowerCase().includes(w));
});
document.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "findprofessor") e.preventDefault(); });
