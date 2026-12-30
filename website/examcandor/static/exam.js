"use strict";
// The professor's pages of one exam: boxes, the list of students, choosing reviewers and what is allowed.
{
  const $ = id => document.getElementById(id), many = (n, word) => `${n.toLocaleString("en")} ${word}${n === 1 ? "" : "s"}`;

  // Every box is also a page of its own. Here it opens over the page, so that nothing typed is lost and an upload goes on.
  const shut = box => {
    const close = box.querySelector("a[data-close]"), home = box.dataset.home || close.pathname + close.search;
    box.remove();
    if (/\/(delete|share|students\/.+|current\/[^/]+(\/professors)?|recordings\/professors|deleted\/.+\/remove)$/.test(location.pathname)) history.replaceState(null, "", home);
  };
  const ready = box => {
    box.removeAttribute("open");
    box.showModal();
    box.addEventListener("close", () => shut(box));   // the Escape key
    const form = box.querySelector("[data-typed]");
    if (!form) return;
    const check = () => { form.querySelector(".bad").disabled = form.elements.name.value.trim() !== form.dataset.typed; };
    form.addEventListener("input", check);
    check();
  };
  const show = box => {
    document.querySelector("dialog")?.remove();
    document.querySelector("main").append(document.adoptNode(box));
    ready(box);
  };
  const read = async (address, more) => {
    const res = await fetch(address, { headers: { Accept: "text/html" }, ...more });
    if (!res.ok) throw new Error();
    return { at: new URL(res.url).pathname, page: new DOMParser().parseFromString(await res.text(), "text/html") };
  };
  // Sharing stays in the box, on the tab where it was opened. Only the button in the heading follows, so that nothing typed is lost.
  document.addEventListener("submit", async e => {
    const form = e.target.closest("form[data-here]");
    if (!form) return;
    e.preventDefault();
    const send = form.querySelector("button:not([type=button])");
    if (send.disabled) return;
    send.disabled = true;
    try {
      const { at, page } = await read(form.action, { method: "POST", body: new URLSearchParams(new FormData(form)) }), box = page.querySelector("dialog");
      if (box) show(box);
      else if (at === form.closest("dialog").dataset.home) form.closest("dialog").close();
      else throw new Error();
    } catch { return form.submit(); }   // the page then says what is wrong, or asks for a login
    const now = await read(location.pathname).catch(() => null), old = $("sharing"), its = now?.page.getElementById("sharing");
    if (!now || !old) return;
    if (its) old.replaceWith(document.adoptNode(its)); else if (now.at === location.pathname) old.remove();
  });
  document.addEventListener("click", async e => {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const close = e.target.closest("[data-close]"), link = e.target.closest("[data-box]");
    if (close) { e.preventDefault(); shut(close.closest("dialog")); }
    if (!link) return;
    e.preventDefault();
    try {
      const box = (await read(link.href)).page.querySelector("dialog");
      if (!box) throw new Error();
      show(box);
    } catch { location.href = link.href; }
  });
  if (document.querySelector("dialog")) ready(document.querySelector("dialog"));

  // The list of students
  if ($("rows")) {
    const rows = [...document.querySelectorAll("#rows [data-find]")], box = row => row.querySelector("input"), seen = () => rows.filter(r => !r.hidden);
    const tick = () => {
      const n = rows.filter(r => box(r).checked).length;
      $("bulk").hidden = !n;
      $("ticked").textContent = `${many(n, "student")} chosen`;
      $("tickall").checked = n > 0 && seen().every(r => box(r).checked);
    };
    const filter = () => {
      const words = $("find").value.toLowerCase().split(/\s+/), show = $("show").value, who = $("who").value;
      for (const r of rows) {
        r.hidden = !words.every(w => r.dataset.find.includes(w)) || show && !r.dataset.is.split(" ").includes(show) || who && r.dataset.who !== who;
        if (r.hidden) box(r).checked = false;   // what cannot be seen is never given away
      }
      $("nobody").hidden = seen().length > 0;
      tick();
    };
    const sort = () => {
      const by = $("order").value, number = r => Number(r.dataset.no);
      rows.sort((a, b) => (by === "az" ? a.dataset.find.localeCompare(b.dataset.find) : by === "left" ? b.dataset.left - a.dataset.left : 0) || number(a) - number(b));
      $("nobody").before(...rows);
    };
    $("order").addEventListener("change", sort);
    if ($("order").value !== "no") sort();   // the browser kept the choice
    for (const id of ["find", "show", "who"]) $(id).addEventListener("input", filter);
    $("find").addEventListener("keydown", e => { if (e.key === "Enter") e.preventDefault(); });
    $("tickall").addEventListener("change", () => { for (const r of seen()) box(r).checked = $("tickall").checked; tick(); });
    $("rows").addEventListener("change", tick);
    $("untick").addEventListener("click", () => { for (const r of rows) box(r).checked = false; tick(); });
    filter();
  }

  // Results: the list follows the choice above it
  if ($("showing")) {
    $("showing").querySelector("button").hidden = true;
    $("showing").addEventListener("change", () => $("showing").submit());
  }

  // Settings: the address can open one of them
  const open = () => { const set = location.hash && document.querySelector(`details.set${location.hash}`); if (set) { set.open = true; set.scrollIntoView({ block: "nearest" }); } };
  addEventListener("hashchange", open);
  open();

  // What a change of what is allowed would do, before it is saved
  $("choices")?.addEventListener("change", e => {
    if (e.target.type !== "radio") return;
    const said = [];
    for (const f of $("choices").querySelectorAll("[data-kind]")) {
      const n = Number(f.dataset.flags), now = f.querySelector(":checked").value === "allowed", was = f.querySelector("[checked]")?.value === "allowed", kind = f.dataset.kind;
      if (now && !was && n) said.push(`${many(n, "flag")} about “${kind}” will be hidden. They come back if you change your mind.`);
      if (!now && was) said.push(n ? `${many(n, "flag")} about “${kind}” will be shown.` : `“${kind}” was allowed before, so check the videos again to find it.`);
    }
    $("effect").textContent = said.join(" ") || "No flags are hidden or shown by this.";
  });

  // Choosing reviewers. steps.js can replace this part of the page, so everything is looked up when it is needed.
  let asked = 0, timer;
  const chosen = () => new Set([...document.querySelectorAll("#picked [data-id]")].map(r => r.dataset.id));
  const row = (id, name, small, done) => {
    const r = $("personrow").content.firstElementChild.cloneNode(true), b = r.querySelector("button");
    r.dataset.id = id; r.dataset.name = name;
    r.querySelector(".face").textContent = (w => w.length > 1 ? w[0][0] + w.at(-1)[0] : name.slice(0, 2))(name.split(/\s+/)).toUpperCase();
    r.querySelector("b").textContent = name;
    r.querySelector("small").textContent = small;
    b.setAttribute("aria-label", `${done ? "Remove" : "Add"} ${name}`);
    if (done) {
      delete b.dataset.pick; b.dataset.unpick = ""; b.textContent = "Remove";
      const field = document.createElement("input");
      field.type = "hidden"; field.name = "reviewer"; field.value = id;
      r.append(field);
    }
    return r;
  };
  const fit = () => {   // hide those who are chosen already from the other two lists
    const its = chosen();
    for (const list of ["hits", "known"]) for (const r of $(list).children) r.hidden = its.has(r.dataset.id);
    $("nopicked").hidden = its.size > 0;
    $("picked").hidden = !its.size;
    $("knownpeople").hidden = ![...$("known").children].some(r => !r.hidden);
    $("hits").hidden = ![...$("hits").children].some(r => !r.hidden);
  };
  const search = async () => {
    const q = $("findperson").value.trim(), mine = ++asked, say = text => { $("hitsay").textContent = text; };
    if (q.length < 2) { $("hits").replaceChildren(); fit(); return say(q ? "Type at least 2 letters." : ""); }
    const res = await fetch(`${$("picker").dataset.find}?q=${encodeURIComponent(q)}`).catch(() => null);
    if (mine !== asked) return;   // more was typed meanwhile
    if (!res?.ok || res.redirected) return say("The search did not work. Try again.");
    const { people, more } = await res.json(), mail = q.includes("@");
    if (mine !== asked) return;
    $("hits").replaceChildren(...people.map(p => row(p.id, p.name, p.department)));
    fit();
    say(!people.length ? `${mail ? "No reviewer has exactly this email address." : "No reviewer has this name."} Check the spelling, or ask the administrator to add them.`
      : more ? "More people match. Type more of the name." : $("hits").hidden ? "Chosen already." : "");
  };
  document.addEventListener("input", e => { if (e.target.id === "findperson") { clearTimeout(timer); timer = setTimeout(search, 200); } });
  document.addEventListener("keydown", e => {   // Enter adds the only person found, and never sends the form
    if (e.key !== "Enter" || e.target.id !== "findperson") return;
    e.preventDefault();
    const its = [...$("hits").children].filter(r => !r.hidden);
    if (its.length === 1) its[0].querySelector("button").click();
  });
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-pick], [data-unpick]"), r = b?.closest("[data-id]");
    if (!b) return;
    if ("pick" in b.dataset) {
      $("picked").append(row(r.dataset.id, r.dataset.name, r.querySelector("small").textContent, true));
      $("findperson").value = ""; $("hits").replaceChildren(); $("hitsay").textContent = ""; asked++;
    } else r.remove();
    $("picker").dataset.changed = "1";
    fit();
    $("findperson").focus();
  });
  document.addEventListener("steps", () => { if ($("picker")) fit(); });
  if ($("picker")) fit();
}
