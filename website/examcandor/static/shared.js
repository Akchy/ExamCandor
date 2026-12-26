"use strict";
// The page that superiors see. Everything on it came with the page; only pictures and videos are fetched. Nothing can be changed.
{
  const $ = id => document.getElementById(id), { base, students } = JSON.parse($("data").textContent), video = $("video"), LEAD = 5, narrow = matchMedia("(max-width:860px)");
  const clock = t => { t = Math.max(0, Math.floor(t)); return `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
  const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`, lasts = s => s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`;
  function make(tag, about = {}, ...inside) { const e = Object.assign(document.createElement(tag), about); e.append(...inside); return e; }
  function place(e, from, length, whole) { e.style.left = `${from / whole * 100}%`; if (length !== null) e.style.width = `${length / whole * 100}%`; return e; }

  let s = null, part = -1, wanted = null;   // the student, the number of the video in the player, and where a video that is loading will begin
  const end = () => Math.max(1, ...s.videos.map(v => v.start + v.length)), length = () => video.duration || s.videos[part].length;
  const now = () => part < 0 ? 0 : s.videos[part].start + (wanted ?? video.currentTime);
  const during = t => s.its.find(x => t >= x.at && t < x.at + Math.max(x.length, 10)) ?? s.its.find(x => t >= x.at - LEAD - 1 && t < x.at);   // or it is about to begin

  // later: show only the picture. The recording is not asked for before somebody plays it, or the log would say it was watched.
  function load(n, t, play, later = false) {
    $("broken").hidden = true;
    if (part === n && video.readyState && wanted === null) { video.currentTime = t; if (play) video.play().catch(() => {}); return tick(); }
    const same = part === n && wanted !== null;
    part = n; wanted = t; video.preload = later ? "none" : "auto";
    if (!same) video.src = `${base}/videos/${s.videos[n].id}`;
    if (play) video.play().catch(() => {});
    tick();
  }
  video.onloadedmetadata = () => { video.playbackRate = Number($("speed").value); video.currentTime = Math.min(wanted ?? 0, Math.max(0, video.duration - .1)); wanted = null; tick(); };
  video.onerror = () => { if (video.getAttribute("src")) $("broken").hidden = false; };
  video.onended = () => { if (part + 1 < s.videos.length) load(part + 1, 0, true); };
  for (const e of ["timeupdate", "seeked", "play", "pause"]) video.addEventListener(e, () => tick());

  function go(t, play = !video.paused, from = t, later = false) {   // from: begin there, but in the same video as t
    if (!s.videos.length) return;
    const n = Math.max(0, s.videos.findLastIndex(v => v.start <= t)), v = s.videos[n];
    load(n, Math.min(Math.max(0, from - v.start), Math.max(0, v.length - .1)), play, later);
  }
  function show(k, play = true) { const x = s.its[k]; go(x.at, play, x.at - LEAD, !play); $("its").children[k].scrollIntoView({ block: "nearest" }); }

  let held = false;   // the cursor of the exam line is being dragged
  function tick() {
    const t = now(), v = s.videos[part], current = s.its.indexOf(during(t));
    $("player").classList.toggle("playing", !video.paused); $("play").setAttribute("aria-label", video.paused ? "Play" : "Pause"); $("now").textContent = clock(t); $("of").textContent = v ? `${clock(t)} of ${clock(end())} in the exam` : "There is no recording.";
    if (!held) place($("head"), t, null, end());
    if (v) { $("seek").value = Math.round((t - v.start) / length() * 1000); $("seek").setAttribute("aria-valuetext", clock(t)); $("seek").style.setProperty("--past", `${$("seek").value / 10}%`); }
    [...$("its").children].forEach((e, k) => e.setAttribute("aria-current", k === current));
    $("strip").querySelectorAll("i").forEach((e, k) => e.classList.toggle("on", k === part));
    $("before").disabled = !s.its.some(x => x.at < t - 3); $("after").disabled = !s.its.some(x => x.at > t + LEAD + 1);
    if ($("ticks").part !== v) {
      $("ticks").part = v;
      $("ticks").replaceChildren(...(v ? s.its.filter(x => x.at < v.start + v.length && x.at + x.length >= v.start) : []).map(x => {
        const a = Math.max(x.at, v.start), b = Math.min(x.at + x.length, v.start + v.length);
        return place(make("i", { className: x.marked ? "mark" : "" }), a - v.start, b - a, v.length);
      }));
    }
  }

  function open(x) {
    s = x; part = -1; wanted = null; video.pause(); video.removeAttribute("src"); video.load(); $("ticks").part = null; $("broken").hidden = true;
    history.replaceState(null, "", `#${s.number}`);
    $("name").textContent = s.name; $("sub").textContent = `No. ${s.number}, ${many(s.its.length, "violation")}, ${clock(end())} recorded`;
    $("note").hidden = !s.note; $("note").lastElementChild.textContent = s.note;
    const whole = end(), step = [60, 300, 600, 900, 1800, 3600].find(n => whole / n <= (narrow.matches ? 5 : 10)) || 7200;
    $("strip").replaceChildren(...s.videos.map(v => place(make("i"), v.start, v.length, whole)), ...s.its.map((i, k) => {
      const b = make("button", { type: "button", className: i.marked ? "mark" : "", title: `${i.what} at ${clock(i.at)}`, onclick: () => show(k) });
      b.setAttribute("aria-label", `Play ${b.title}`); return place(b, i.at, i.length, whole);
    }), make("span", { id: "head" }), make("span", { id: "tip", hidden: true }));
    $("axis").replaceChildren(...Array.from({ length: Math.floor(whole / step) + 1 }, (_, k) => place(make("span", { className: k && k * step > whole * .95 ? "last" : "" }, clock(k * step).slice(0, -3)), k * step, null, whole)));
    $("its").replaceChildren(...s.its.map((i, k) => make("button", { type: "button", className: `it${i.marked ? " mark marked" : ""}`, title: "Play this moment", onclick: () => show(k) },
      ...(i.picture ? [make("img", { src: base + i.picture, alt: "", loading: "lazy", width: 96, height: 54 })] : []),
      make("span", {}, make("b", {}, i.what), make("small", {}, clock(i.at) + (i.length ? ` for ${lasts(i.length)}` : "")), make("span", { className: "words" }, i.text)))));
    if (!s.its.length) $("its").append(make("p", { className: "soft" }, "Nothing is confirmed about this student any more."));
    $("its").scrollTop = 0; list();
    const first = s.its.find(i => i.picture); video.poster = first ? base + first.picture : "";
    if (s.its.length) show(0, false); else go(0, false, 0, true);
  }

  function list() {
    const words = $("q").value.toLowerCase().split(/\s+/).filter(Boolean), by = $("sort").value;
    const its = students.filter(x => { const text = [x.name, x.note, ...x.its.flatMap(i => [i.what, i.text])].join(" ").toLowerCase(); return words.every(w => /^\d+$/.test(w) ? String(x.number) === w : text.includes(w)); })
      .sort((a, b) => (by === "most" ? b.its.length - a.its.length : 0) || (by === "name" ? a.name.localeCompare(b.name) : 0) || a.number - b.number);
    $("count").textContent = words.length ? `${its.length} of ${many(students.length, "student")}` : all;
    $("students").replaceChildren(...its.map(x => {
      const b = make("button", { type: "button", onclick: () => { open(x); if (narrow.matches) document.body.classList.add("nolist"); } }, make("span", {}, x.name, make("small", {}, `No. ${x.number}`)), make("span", { className: "num", title: many(x.its.length, "violation") }, String(x.its.length)));
      b.setAttribute("aria-current", x === s); return make("li", {}, b);
    }));
    if (!its.length) $("students").append(make("li", { className: "soft" }, "No student matches."));
  }

  const all = $("count").textContent, flip = () => video.paused ? video.play().catch(() => {}) : video.pause();
  const full = () => document.fullscreenElement ? document.exitFullscreen() : $("player").requestFullscreen().catch(() => {});
  $("play").onclick = video.onclick = flip; $("full").onclick = video.ondblclick = full;
  $("speed").onchange = () => { video.playbackRate = Number($("speed").value); };
  $("seek").oninput = () => { if (part >= 0) load(part, $("seek").value / 1000 * length(), !video.paused); };

  // The exam line: the time under the mouse, and a cursor that can be dragged. The recording follows when it is let go.
  const under = e => { const b = $("strip").getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)) * end(); };
  const point = e => {
    const t = under(e), x = s.its.find(i => t >= i.at && t < i.at + Math.max(i.length, end() / 200)), wide = $("strip").clientWidth;
    $("tip").textContent = clock(t) + (x ? `, ${x.what}` : ""); $("tip").hidden = false;
    const half = $("tip").offsetWidth / 2; $("tip").style.left = `${Math.min(wide - half, Math.max(half, t / end() * wide))}px`;
    if (held) place($("head"), t, null, end());
  };
  $("strip").onpointerdown = e => { if (e.button || e.target.closest("button")) return; e.preventDefault(); held = true; $("strip").setPointerCapture(e.pointerId); point(e); };
  $("strip").onpointermove = point;
  $("strip").onpointerleave = () => { if (!held) $("tip").hidden = true; };
  $("strip").onpointerup = e => { if (held) { held = false; $("tip").hidden = true; go(under(e)); } };
  $("strip").onpointercancel = () => { held = false; $("tip").hidden = true; tick(); };

  // The widths of the list and the violations. The recording takes the rest, so it gets bigger or smaller with them. Kept in this browser.
  function grip(id, name, before, least, rest) {   // before: what is left of it. rest: how much stays for the other side
    const bar = $(id), root = document.documentElement, most = () => Math.max(least, bar.parentElement.clientWidth - rest);
    const set = (w, keep = true) => {
      if (w) root.style.setProperty(name, `${w = Math.round(Math.min(most(), Math.max(least, w)))}px`); else root.style.removeProperty(name);
      bar.setAttribute("aria-valuenow", w || Math.round(before.offsetWidth));
      if (keep) try { if (w) localStorage.setItem(name, w); else localStorage.removeItem(name); } catch { /* it works without */ }
    };
    const kept = () => { try { return Number(localStorage.getItem(name)); } catch { return 0; } };
    bar.onpointerdown = e => {
      if (e.button) return;
      e.preventDefault(); bar.setPointerCapture(e.pointerId); bar.classList.add("held"); document.body.classList.add("resizing");
      const from = e.clientX, w = before.offsetWidth;
      bar.onpointermove = m => set(w + m.clientX - from);
      bar.onpointerup = bar.onpointercancel = () => { bar.onpointermove = null; bar.classList.remove("held"); document.body.classList.remove("resizing"); };
    };
    bar.ondblclick = () => set(0);
    bar.onkeydown = e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); e.stopPropagation(); set(before.offsetWidth + (e.key === "ArrowLeft" ? -20 : 20)); } };
    addEventListener("resize", () => { if (kept()) set(kept(), false); });
    set(kept(), false);
  }
  grip("listgrip", "--list", $("list"), 140, 620); grip("sidegrip", "--its", $("its"), 230, 320);
  $("before").onclick = () => show(s.its.findLastIndex(x => x.at < now() - 3)); $("after").onclick = () => show(s.its.findIndex(x => x.at > now() + LEAD + 1));
  $("q").oninput = $("sort").onchange = list; $("listbutton").onclick = () => document.body.classList.toggle("nolist");
  document.addEventListener("fullscreenchange", () => { const words = document.fullscreenElement ? "Leave full screen" : "Full screen"; $("full").setAttribute("aria-label", words); $("full").title = `${words} (F)`; });
  document.addEventListener("keydown", e => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, select")) return;
    if (e.key === " " && (!e.target.closest("button") || e.target.closest(".it"))) { e.preventDefault(); flip(); }   // Enter still plays the chosen moment
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); go(now() + (e.key === "ArrowLeft" ? -5 : 5)); }
    else if (e.key.toLowerCase() === "f") full();
  });
  document.addEventListener("keyup", e => { if (e.key === " " && e.target.closest?.(".it")) e.preventDefault(); });
  if (narrow.matches) document.body.classList.add("nolist");
  open(students.find(x => `#${x.number}` === location.hash) || students[0]);
}
