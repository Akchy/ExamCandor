"use strict";
const $ = id => document.getElementById(id);
const LEAD = 5, EVERY = 15000, EXAM = $("review").dataset.exam, OWNER = $("review").dataset.owner === "1";
const WORD = { confirmed: ["Confirmed", "ink"], dismissed: ["Dismissed", "grey"], unsure: ["Not sure", "amber"], "": ["To review", "blue"] };
// A flag is one student and one app. It has a picture for every time the app was seen. A separate flag has some of an app's
// pictures; its app is then "email/3f2a" and its kind is "email".
let showing = "left";          // which students the list shows: all, left (to review) or found (has incidents)
let only = { app: "", unsure: false };   // from a link on another page: one app, or the flags somebody was not sure about
let later = new Set();        // the professor's own "Not sure" since this student was opened: not asked again right away
let students = [], student = null, current = null, shot = 0, undo = null, waiting = 0, actions = 0, answering = false;
let out = new Map();          // {app: the pictures that are left out of the answer}
let picking = null;           // the pictures ticked for a separate flag, while they are being chosen
let noting = null;            // the picture whose own note is being typed
const images = new Map();     // kept, so that a picture is not fetched again each time the page is drawn

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;   // screen text is never treated as HTML
  if (cls) e.className = cls;
  return e;
}
function button(text, action, cls) { const b = el("button", text, cls); b.type = "button"; b.onclick = action; return b; }
function show(id, yes) { $(id).hidden = !yes; }
const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const who = x => x.by_removed ? el("span", x.by, "removed") : x.by;
function say(text, bad) { $("status").textContent = text; $("status").className = bad ? "bad" : ""; }
function clock(s) {
  s = Math.max(0, Math.floor(s));
  const pad = n => String(n).padStart(2, "0");
  return `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
}
async function api(path, body) {
  let res;
  try {
    res = await fetch(path, { headers: { Accept: "application/json", ...(body && { "Content-Type": "application/json" }) },
      ...(body && { method: "POST", body: JSON.stringify(body) }) });
  } catch { throw new Error("The website cannot be reached. Your last answer may not be saved."); }
  if (res.redirected || res.status === 401) throw new Error("You are logged out. Log in again in another tab, then carry on here.");
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
const called = s => s.name === null ? `Student ${s.number}` : s.name;

// Students
async function loadStudents() { students = await api(`/exams/${EXAM}/students`); drawStudents(); }
const over = s => s.checked + s.failed >= s.videos;
// What still needs an answer. A flag that a reviewer was not sure about waits for the professor.
const needs = f => only.unsure ? f.answer === "unsure" : !f.answer || OWNER && f.answer === "unsure";
const ofApp = s => Object.entries(s.apps).filter(([app]) => !only.app || app.split("/")[0] === only.app).map(([, f]) => f);
const todo = s => s.left + (OWNER ? s.unsure : 0);
const found = (s, severity) => Object.values(s.apps).filter(f => f.severity === severity && f.answer !== "dismissed").length;
function matches(s) {
  const its = ofApp(s);
  return { left: its.some(needs), found: its.some(f => f.answer !== "dismissed") || !only.app && s.marked > 0, all: !only.app || its.length > 0 }[showing];
}
function ordered() {   // the list, and also which student comes next
  const az = (a, b) => OWNER && called(a).localeCompare(called(b)) || a.number - b.number, by = $("order").value;   // a reviewer sees only numbers
  const more = (f, g) => (a, b) => f(b) - f(a) || g(a, b);
  return [...students].sort(by === "review" ? more(todo, az) : by === "incidents" ? more(s => found(s, "violation"), more(s => found(s, "suspicious"), az)) : az);
}
function shownStudents() {
  const words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const named = s => words.every(w => /^\d+$/.test(w) ? String(s.number).startsWith(w) || (s.name || "").includes(w) : called(s).toLowerCase().includes(w));
  return ordered().filter(s => named(s) && (matches(s) || s.id === student?.id && !words.length));
}
function nextStudent(test = s => ofApp(s).some(needs)) {   // the next one down the list, then from the top
  const its = ordered(), at = its.findIndex(s => s.id === student?.id);
  return [...its.slice(at + 1), ...its.slice(0, Math.max(0, at))].find(test);
}
function appName() {   // of the app that a link asked for
  const [key, f] = students.flatMap(s => Object.entries(s.apps)).find(([app]) => app.split("/")[0] === only.app) || ["", { name: "" }];
  return key === only.app ? f.name : f.name.split(": ")[0];
}
function work(s) {   // the line under a student's name
  if (s.left) return "To review";
  if (OWNER && s.unsure) return "Not sure";
  const what = [s.confirmed && `${s.confirmed} confirmed`, s.unsure && `${s.unsure} for the professor`, s.marked && `${s.marked} marked`].filter(Boolean);
  if (!over(s)) what.push(s.stopped ? "not checked yet" : "being checked");
  const text = what.join(", ") || (s.flags ? "All dismissed" : "No flags");
  return text[0].toUpperCase() + text.slice(1);
}
function counted(s) {   // how many flags wait for an answer, or else a dot: red, something is confirmed or marked. Orange, not sure. Green, all dismissed
  const n = todo(s);
  if (n) {
    const e = el("span", n, `cnt ${s.left ? "" : "ask"}`);
    e.title = `${many(n, "flag")} to review`; e.setAttribute("role", "img"); e.setAttribute("aria-label", e.title);
    return [e];
  }
  const tone = s.confirmed || s.marked ? "found" : s.unsure ? "ask" : s.flags && over(s) ? "fine" : "", dot = el("i", undefined, `dot ${tone}`);
  dot.setAttribute("aria-hidden", "true");   // the line under the name says it
  return tone ? [dot] : [];
}
function drawStudents() {
  const shown = shownStudents(), focus = document.activeElement?.dataset?.id, top = $("students").scrollTop;
  $("students").replaceChildren(...shown.map(s => {
    const b = button(undefined, () => run(() => openStudent(s.id)));
    b.dataset.id = s.id;
    const text = el("span");
    text.append(el("b", called(s)), el("small", work(s))); text.firstChild.title = called(s);   // a long name is cut off
    b.append(text, ...counted(s));
    if (s.id === student?.id) { b.className = "on"; b.setAttribute("aria-current", "true"); }
    return b;
  }));
  if (!shown.length) $("students").append(el("p", "No student matches.", "soft"));
  $("students").scrollTop = top;
  if (focus) $("students").querySelector(`[data-id="${focus}"]`)?.focus();
  $("count").textContent = `${shown.length} of ${many(students.length, "student")}`;
  for (const b of document.querySelectorAll("[data-show]")) b.setAttribute("aria-pressed", b.dataset.show === showing);
  const what = [appName(), only.unsure && "Not sure"].filter(Boolean).join(", ");
  show("only", what); $("onlywhat").textContent = what;
  const sum = k => students.reduce((n, s) => n + s[k], 0), flags = sum("flags"), left = sum("left");
  $("totals").replaceChildren(`${flags - left} of ${flags}`, el("span", ` ${flags === 1 ? "flag" : "flags"} answered`));   // a phone shows only the numbers
  $("progress").max = flags || 1; $("progress").value = flags - left;
  $("bar").className = `bar ${flags && !left ? "green" : "blue"}`;
}
async function openStudent(id) {
  await saveNotes();
  const got = await api(`/students/${id}`);
  student = got; current = null; out = new Map(); later = new Set(); openAll(false);
  closeMark();
  history.replaceState(null, "", `${location.pathname}${location.search}#${id}`);
  show("body", true); show("empty", false); $("who").textContent = $("listname").textContent = called(student);
  show("player", student.videos.length);
  $("seek").max = Math.floor(examEnd());
  const end = examEnd(), long = end >= 3600;
  $("axis").replaceChildren(...[0, 1, 2, 3, 4].map(i => el("span", long ? clock(end * i / 4).slice(0, -3) : clock(end * i / 4).slice(2))));
  drawStudents();
  $("students").querySelector(".on")?.scrollIntoView({ block: "nearest" });
  choose(firstFlag());
  if (!current && student.videos.length) load(0, 0);
  scrollTo(0, 0);
}
// What to look at first: something that fits what the list shows.
function firstFlag() {
  const its = student.flags.filter(f => !only.app || f.kind === only.app);
  return its.find(needs) || showing === "found" && its.find(f => f.answer !== "dismissed") || showing !== "left" && its[0] || null;
}
const refresh = f => f && student.flags.find(x => x.app === f.app) || null;

// One flag
const examEnd = () => Math.max(1, ...student.videos.map(v => v.start + v.duration));
function outs(f) {   // what was dismissed in a flag that was not dismissed as a whole
  if (!out.has(f.app)) out.set(f.app, new Set(f.answer === "dismissed" ? [] : f.pictures.filter(p => p.answer === "dismissed").map(p => p.id)));
  const left = new Set([...out.get(f.app)].filter(id => f.pictures.some(p => p.id === id)));
  out.set(f.app, left);
  return left;
}
function image(p) {
  if (!images.has(p.url)) {
    const img = new Image(160, 90);
    img.loading = "lazy"; img.alt = ""; img.src = p.url;
    images.set(p.url, img);
  }
  return images.get(p.url);
}
function choose(flag, picture) {
  const moved = flag && flag.app !== current?.app;
  if (moved || !flag) { picking = noting = null; }
  current = flag || null;
  if (!flag) video.pause();
  else {
    if (picture === undefined) picture = moved ? Math.max(0, flag.pictures.findIndex(p => !p.answer)) : Math.min(shot, flag.pictures.length - 1);
    if (moved) { $("note").value = flag.note; $("more").open = false; }
    if (moved || picture !== shot) { shot = picture; fresh = flag.pictures[shot]; load(fresh.video - 1, fresh.t); }
  }
  draw();
}
function draw() { drawFlag(); drawFinished(); drawPictures(); drawFlags(); drawMarks(); drawLine(); }
function drawFlag() {
  const f = current;
  show("chosen", f);
  if (!f) return;
  const p = f.pictures[shot], n = f.pictures.length, left = outs(f).size, kept = n - left;
  $("title").textContent = f.name;
  $("state").textContent = WORD[f.answer][0]; $("state").className = `pill ${WORD[f.answer][1]}`; show("state", f.answer);
  show("from", f.set); $("fromapp").textContent = `Separated from ${f.of}.`;
  show("again", f.new);
  $("again").textContent = `${many(f.new, "picture")} ${f.new === 1 ? "is" : "are"} new since this was answered. Please answer again.`;
  show("asked", OWNER && f.answer === "unsure");
  if (!$("asked").hidden) {
    const by = el("b"); by.append(who(f), " was not sure");
    $("asked").replaceChildren(by, ...(f.note ? [el("p", `“${f.note}”`)] : []), ...f.pictures.flatMap((x, i) => {
      if (!x.note) return [];
      const line = el("p"); line.append(button(clock(x.start), () => look(i), "linkish"), ` “${x.note}”`);
      return [line];
    }));
  }
  $("sev").textContent = `The AI model says, at ${clock(p.start)}`;
  $("why").textContent = f.app === "unreadable" ? `The AI model gave a broken answer, so it decided nothing. Look for yourself. ${p.explanation}` : p.explanation;
  show("more", p.rule || p.evidence.length);
  $("rule").textContent = p.rule ? `Rule: ${p.rule}` : "";
  $("evidence").replaceChildren(...p.evidence.map(e => el("li", e)));
  for (const b of document.querySelectorAll(".answers button")) {
    b.setAttribute("aria-pressed", b.dataset.answer === f.answer);
    b.disabled = !kept && b.dataset.answer !== "dismissed";
  }
  const covers = !left ? "" : kept ? `Counts for ${kept} of ${n} times. ${left} left out.` : "Every time is left out, so there is nothing to confirm.";
  show("covers", covers || f.answer);
  $("covers").replaceChildren(...f.answer ? ["Answered by ", who(f), ". "] : [], covers);
  $("notelabel").textContent = `Note${OWNER ? "" : " for the professor"}${n > 1 ? `, about ${n === 2 ? "both" : `all ${n}`} times` : ""}`;
  show("clear", f.answer || f.new);
}
const length = s => s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min${s % 60 >= 1 ? ` ${Math.round(s % 60)} s` : ""}`;
function drawPictures() {
  const f = current;
  show("sheet", f);
  if (!f) return;
  const n = f.pictures.length, left = outs(f), focus = document.activeElement?.dataset?.key, at = $("pictures").scrollLeft;
  if (picking) picking = new Set([...picking].filter(id => f.pictures.some(p => p.id === id)));
  if (n < 2) picking = null;
  $("sheettitle").textContent = n === 1 ? "Seen once" : `Seen ${n} times${left.size ? `, ${left.size} left out` : ""}`;
  show("sheettext", n > 1); show("separate", n > 1 && !picking); show("setform", picking); show("timeform", noting);
  if (picking) { $("setsave").textContent = `Make a separate flag${picking.size ? ` (${many(picking.size, "time")})` : ""}`; $("setsave").disabled = !picking.size || picking.size === n; }
  if (noting) $("timelabel").textContent = `Note about ${clock(f.pictures[shot].start)} only`;
  $("pictures").replaceChildren(...f.pictures.map((p, i) => {
    const box = el("div", undefined, `shot${i === shot ? " on" : ""}${left.has(p.id) ? " out" : ""}`), text = el("span", `${clock(p.start)}, ${length(p.duration)}`), when = clock(p.start);
    const see = button(undefined, () => run(async () => { await saveNotes(); look(i); }), "see");
    see.dataset.key = `see ${p.id}`; see.setAttribute("aria-pressed", i === shot);
    if (f.new && !p.answer) text.append(", new");
    see.append(image(p), text);
    box.append(see);
    if (n === 1) return box;
    const own = el("small", p.note), foot = el("div", undefined, "foot");
    own.title = p.note; own.hidden = !p.note; own.dataset.own = p.id;
    if (picking) {
      const label = el("label", undefined, "pickit"), tick = el("input");
      tick.type = "checkbox"; tick.checked = picking.has(p.id); tick.dataset.key = `tick ${p.id}`; tick.setAttribute("aria-label", `Choose ${when}`);
      tick.onchange = () => { if (tick.checked) picking.add(p.id); else picking.delete(p.id); drawPictures(); };
      label.append(tick, "Choose"); foot.append(label);
    } else {
      const skip = button(left.has(p.id) ? "Put back" : "Leave out", () => leave(p.id)), note = button(p.note ? "Edit note" : "Note", () => startNote(i));
      skip.dataset.key = `skip ${p.id}`; note.dataset.key = `note ${p.id}`;
      skip.setAttribute("aria-label", `${skip.textContent} ${when}`); note.setAttribute("aria-label", `Note about ${when}`);
      foot.append(skip, note);
    }
    box.append(own, foot);
    return box;
  }));
  const row = $("pictures"), on = row.children[shot];
  row.scrollLeft = at;
  if (on.offsetLeft - row.offsetLeft < row.scrollLeft || on.offsetLeft - row.offsetLeft + on.offsetWidth > row.scrollLeft + row.clientWidth) row.scrollLeft = on.offsetLeft - row.offsetLeft - 20;
  if (focus) row.querySelector(`[data-key="${focus}"]`)?.focus({ preventScroll: true });
}
function look(n) {   // show a picture large, standing still. Play starts a little before it.
  if (!current?.pictures[n]) return;
  if (n !== shot) noting = null;
  shot = n; fresh = current.pictures[n];
  load(fresh.video - 1, fresh.t);
  draw();
}
function flagButton(f, i) {
  const b = button(undefined, () => run(async () => { openAll(false); await saveNotes(); choose(refresh(f)); })), text = el("span", f.name);
  text.append(el("small", f.new ? `${f.new} new` : f.answer ? WORD[f.answer][0] : f.pictures.length === 1 ? "Seen once" : `Seen ${f.pictures.length} times`));
  const state = el("span", { confirmed: "✓", dismissed: "✕", unsure: "?" }[f.answer] || i + 1, `state ${f.answer}`);
  state.setAttribute("aria-hidden", "true");
  b.append(state, text);
  b.title = f.name; b.dataset.flag = f.app;
  if (f.app === current?.app) { b.className = "on"; b.setAttribute("aria-current", "step"); }
  return b;
}
function drawFlags() {
  const row = $("flags"), focus = document.activeElement?.dataset?.flag, inAll = $("allflags").contains(document.activeElement), top = $("allflags").scrollTop, its = student.flags;
  show("strip", its.length);
  row.replaceChildren(...its.map(flagButton));
  $("allflags").replaceChildren(...its.map(flagButton)); $("allflags").scrollTop = top;
  $("alltext1").textContent = `All ${many(its.length, "flag")}`; $("allleft").textContent = `${its.filter(f => !f.answer || OWNER && f.answer === "unsure").length} to review`;
  fitFlags();
  if (focus) (inAll && !$("allflags").hidden ? $("allflags") : row).querySelector(`[data-flag="${focus}"]`)?.focus({ preventScroll: true });
  const parts = [];   // failed videos that follow each other are one part
  for (const v of student.videos) {
    if (v.state !== "failed") { parts.push(null); continue; }
    if (parts.at(-1)) parts.at(-1)[1] = v.start + v.duration; else parts.push([v.start, v.start + v.duration]);
  }
  $("unchecked").replaceChildren(...parts.filter(Boolean).map(([a, b]) => {
    const box = el("div", undefined, "advice"), text = el("div");
    text.append(el("b", `${clock(a)} to ${clock(b)} was not checked`), el("p", "The AI model could not read this part. Please watch it yourself."));
    box.append(text, button("Watch", () => goTo(a, true)));
    return box;
  }));
}
// Keep the flag that is open in view, with the one before it. The button for all of them is there only when they do not fit.
function fitFlags() {
  const row = $("flags"), on = row.querySelector(".on") || row.lastElementChild;
  show("allbutton", false);
  const more = row.scrollWidth > row.clientWidth;
  show("allbutton", more); $("strip").classList.toggle("over", more);
  if (!more) openAll(false);
  if (on) row.scrollLeft = (on.previousElementSibling || on).offsetLeft - row.offsetLeft;
}
function openAll(open) { show("allflags", open); $("allbutton").setAttribute("aria-expanded", open); }
$("allbutton").onclick = () => openAll($("allflags").hidden);
document.addEventListener("click", e => { if (!e.target.closest("#allflags, #allbutton")) openAll(false); });
new ResizeObserver(() => { if (student) fitFlags(); }).observe($("strip"));
function drawFinished() {
  const s = student, n = w => s.flags.filter(f => f.answer === w).length;
  const following = current && nextStudent();
  show("then", following); if (following) $("thenname").textContent = called(following);
  show("finished", !current);
  if (current) return;
  const sum = k => students.reduce((t, x) => t + x[k], 0), next = nextStudent(), app = only.app, open = students.reduce((t, x) => t + todo(x), 0), busy = s.videos.some(v => v.state === "new" || v.state === "running");
  const others = !next && (app || only.unsure) && open, being = students.filter(x => !over(x)).length;
  const stopped = students.some(x => x.stopped), doubts = OWNER && !next && !others ? sum("unsure") : 0;
  $("finishedtitle").textContent = others ? app ? `No more ${appName()} flags to review` : "Nothing more to look at here"
    : n("") ? "Choose a flag above" : busy ? stopped ? "The check is stopped" : "This student is still being checked" : s.flags.length ? `${called(s)} is ${OWNER && n("unsure") ? "answered" : "done"}` : "No flags";
  $("finishedtext").textContent = others ? `${many(open, "flag")} still to review.` : busy ? stopped ? "Part of this student's recording is not checked yet." : "New flags appear here by themselves."
    : s.flags.length ? `${n("confirmed")} confirmed, ${n("dismissed")} dismissed${n("unsure") ? `, ${n("unsure")} ${OWNER ? "not sure" : "for the professor"}` : ""}.` : "The AI model found nothing here. It can miss things.";
  show("next", next); show("others", others); show("thatsall", !next && !others); show("home", !next && !others && !doubts);
  show("doubts", doubts); $("doubts").textContent = doubts === 1 ? "Look at it" : "Look at them";
  if (next) $("nextname").textContent = `Next: ${called(next)}`;
  $("alltitle").textContent = doubts ? `${many(doubts, "flag")} still need${doubts === 1 ? "s" : ""} your view.` : being ? "That is all for now." : "Every flag is answered. Thank you.";
  const are = `${many(being, "student")} ${being === 1 ? "is" : "are"}`;
  $("alltext").textContent = being ? stopped ? `${are} not checked yet. New flags can appear when ${OWNER ? "you carry on with the check" : "the professor carries on"}.` : `${are} still being checked. Come back later.`
    : doubts ? "Everything else is answered." : `${sum("confirmed")} confirmed, ${sum("dismissed")} dismissed, ${sum("unsure")} not sure.`;
}
$("next").onclick = $("then").onclick = () => run(async () => { const s = nextStudent(); if (s) await openStudent(s.id); });
const all = () => run(async () => {   // every app and every student again
  showing = "left"; only = { app: "", unsure: false }; later = new Set(); $("search").value = "";
  if (student.flags.some(needs)) { drawStudents(); return choose(firstFlag()); }
  const s = nextStudent();
  if (s) await openStudent(s.id);
});
$("others").onclick = $("doubts").onclick = all;

// The line under the recording: the whole exam, although it is many videos
function drawLine() {
  const end = examEnd(), f = current, part = (a, long, cls) => { const i = el("i", undefined, cls); i.style.left = `${100 * a / end}%`; i.style.width = `${100 * long / end}%`; return i; };
  $("marksonline").replaceChildren(
    ...student.flags.filter(x => x !== f).flatMap(x => x.pictures.map(p => part(p.start, p.duration, ""))),
    ...student.videos.filter(v => v.state !== "done").map(v => part(v.start, v.duration, v.state)),
    ...(f ? f.pictures.map(p => part(p.start, p.duration, `now ${p.severity}${outs(f).has(p.id) ? " out" : ""}`)) : []),
    ...student.marks.map(m => part(m.start, LEAD, "mark")));
}
const video = $("video");
let fresh = null;     // the picture that was just chosen: Play then starts a little before it
let playing = null;   // [student id, number of the video from 0] in the player
let wanted = null;    // where the player is going while a video is still loading
const now = () => wanted ?? (playing ? student.videos[playing[1]].start + video.currentTime : 0);
function place() {
  if (!student || !playing || playing[0] !== student.id) return;
  const t = now();
  $("headline").style.left = `${100 * t / examEnd()}%`;
  $("seek").value = t; $("seek").setAttribute("aria-valuetext", clock(t));
  $("time").textContent = clock(t);   // the end is on the line above
}
function load(n, t, play = false) {
  t = Math.max(0, t);
  const go = () => {
    wanted = null;
    video.currentTime = t; video.playbackRate = Number($("speed").value);
    if (play) video.play().catch(() => {}); else video.pause();
    place();
  };
  if (playing?.[0] === student.id && playing[1] === n && video.readyState) return go();
  playing = [student.id, n]; wanted = student.videos[n].start + t;
  video.onloadedmetadata = go;
  video.poster = fresh && fresh.video - 1 === n ? fresh.url : "";
  video.src = `/videos/${student.videos[n].id}`;
  place();
}
function goTo(t, play = !video.paused) {   // a time in the exam
  t = Math.min(examEnd() - 1, Math.max(0, t));
  const n = Math.max(0, student.videos.findLastIndex(v => v.start <= t)), v = student.videos[n];
  fresh = null;
  load(n, Math.min(t - v.start, Math.max(0, v.duration - 1)), play);
}
video.onerror = () => { if (video.error) { wanted = null; say("This video could not be played.", true); } };
video.onended = () => { if (playing[1] + 1 < student.videos.length) { fresh = null; load(playing[1] + 1, 0, true); } };
video.onplay = video.onpause = () => $("player").classList.toggle("playing", !video.paused);
video.ontimeupdate = video.onseeked = place;
const toggle = () => {
  if (!video.paused) return video.pause();
  if (fresh) { const p = fresh; fresh = null; video.currentTime = Math.max(0, p.t - LEAD); }
  video.play().catch(() => {});
};
$("play").onclick = video.onclick = toggle;
$("seek").oninput = () => goTo(Number($("seek").value));
$("seek").onchange = () => $("seek").blur();   // so that the arrow keys go to pictures and flags again
$("fullscreen").onclick = () => document.fullscreenElement ? document.exitFullscreen() : $("player").requestFullscreen().catch(() => {});
$("speed").onchange = () => { video.playbackRate = Number($("speed").value); $("speed").blur(); };
for (const b of document.querySelectorAll("[data-jump]")) b.onclick = () => goTo(now() + Number(b.dataset.jump));

// The size of the recording: drag the bar under it. Kept in this browser.
function resize(h) {   // no height: back to the usual size
  if (h) h = Math.round(Math.min(video.clientWidth * 9 / 16, Math.max(140, h)));
  if (h) document.documentElement.style.setProperty("--shown", `${h}px`); else document.documentElement.style.removeProperty("--shown");
  try { if (h) localStorage.setItem("size", h); else localStorage.removeItem("size"); } catch { /* it works without */ }
}
$("size").onpointerdown = e => {
  if (e.button) return;
  e.preventDefault();
  const bar = $("size"), from = e.clientY, h = video.clientHeight;
  bar.setPointerCapture(e.pointerId); bar.classList.add("on");
  bar.onpointermove = m => { if (m.clientY !== from) resize(h + m.clientY - from); };
  bar.onpointerup = bar.onpointercancel = () => { bar.onpointermove = null; bar.classList.remove("on"); };
};
$("size").ondblclick = () => resize();

// The width of the student list: drag its edge. Kept in this browser.
function widen(w) {   // no width: back to the usual one
  if (w) w = Math.round(Math.max(250, Math.min(w, 600, innerWidth * .45)));
  if (w) document.documentElement.style.setProperty("--list", `${w}px`); else document.documentElement.style.removeProperty("--list");
  try { if (w) localStorage.setItem("list-width", w); else localStorage.removeItem("list-width"); } catch { /* it works without */ }
}
$("wide").onpointerdown = e => {
  if (e.button) return;
  e.preventDefault();
  const bar = $("wide"), from = e.clientX, w = $("list").offsetWidth;
  bar.setPointerCapture(e.pointerId); bar.classList.add("on");
  bar.onpointermove = m => { if (m.clientX !== from) widen(w + m.clientX - from); };
  bar.onpointerup = bar.onpointercancel = () => { bar.onpointermove = null; bar.classList.remove("on"); };
};
$("wide").ondblclick = () => widen();

// What the AI missed
let spot = null;   // the place being marked; the player may move on meanwhile
function openMark() {
  if (!student?.videos.length || !playing) return;
  video.pause();
  spot = { video: playing[1] + 1, t: Math.round((now() - student.videos[playing[1]].start) * 10) / 10 };
  $("markat").textContent = `What did the AI model miss at ${clock(now())}?`;
  show("markform", true);
  $("marknote").focus();
}
function closeMark() { spot = null; $("markform").reset(); show("markform", false); }
$("mark").onclick = openMark;
$("markcancel").onclick = closeMark;
$("markform").onsubmit = e => {
  e.preventDefault();
  if (answering) return;
  answering = true;
  run(async () => {
    if (!spot) return;
    await saveNotes();
    student = await api(`/students/${student.id}/marks`, { ...spot, severity: $("markform").elements.severity.value, note: $("marknote").value });
    closeMark(); choose(refresh(current)); say("Marked.");
    await loadStudents();
  }).finally(() => { answering = false; });
};
function drawMarks() {
  show("marked", student.marks.length);
  $("marks").replaceChildren(...student.marks.map(m => {
    const row = el("div"), text = el("div"), by = el("small", `${clock(m.start)}, ${m.severity}, marked by `);
    by.append(who(m), m.flagged ? ". The AI model flags this by now." : "");
    text.append(el("i"), m.note, by);
    row.append(text, button("Watch", () => { goTo(m.start - LEAD, true); }, "linkish"));
    if (m.mine) {
      const remove = button("Remove", () => run(async () => {
        if (!confirm("Remove this mark?")) return;
        await saveNotes();
        student = await api(`/students/${student.id}/marks/${m.id}/remove`, {});
        choose(refresh(current)); say("Removed.");
        await loadStudents();
      }), "linkish");
      remove.setAttribute("aria-label", `Remove the mark at ${clock(m.start)}`);
      row.append(remove);
    }
    return row;
  }));
}

// Answers and notes
const CHANGED = "This changed while you were looking, or somebody else answered. Nothing was saved. Look again.";
const answersOf = f => Object.fromEntries(f.pictures.map(p => [p.id, p.answer]));
const item = (app, more) => { const f = student.flags.find(x => x.app === app); return { app, answers: {}, notes: {}, note: f?.note ?? "", stamp: f?.stamp ?? "", ...more }; };
function setUndo(back) { undo = back && { id: student.id, back }; $("undo").disabled = !undo; }
async function send(items) {   // items: [{app, answers: {picture: answer}, notes: {picture: note}, note, stamp}]
  const got = await api(`/students/${student.id}/answers`, { items });
  student = got.student;
  say(got.changed ? CHANGED : "Saved.", !!got.changed);
  return !got.changed;
}
function typed() {   // what is in the note fields and not saved yet, or null
  const f = current, p = noting && f?.pictures.find(x => x.id === noting);
  if (!f) return null;
  const notes = p && $("timenote").value.trim() !== p.note ? { [p.id]: $("timenote").value } : {};
  return $("note").value.trim() !== f.note || p && p.id in notes ? { note: $("note").value, notes } : null;
}
async function saveNotes() {
  const new_ = typed(), f = current;
  if (!new_) return;
  const before = { note: f.note, notes: Object.fromEntries(Object.keys(new_.notes).map(id => [id, f.pictures.find(p => p.id === id).note])) };
  const saved = await send([item(f.app, { ...new_, stamp: f.stamp })]);
  current = refresh(f) || f;
  shot = Math.min(shot, current.pictures.length - 1);
  $("note").value = current.note;
  if (noting) $("timenote").value = current.pictures.find(p => p.id === noting)?.note ?? "";
  if (saved) { const { stamp } = current; setUndo(() => send([item(f.app, { ...before, stamp })])); }
}
async function answer(value) {
  const f = current, left = outs(f), before = answersOf(f), all = left.size === f.pictures.length, asked = needs(f);
  if (all && value && value !== "dismissed") return;
  const answers = Object.fromEntries(f.pictures.map(p => [p.id, value && left.has(p.id) ? "dismissed" : value]));
  const saved = await send([item(f.app, { answers, note: $("note").value, ...typed(), stamp: f.stamp })]);
  if (saved) {   // an undo takes back the answer, not the note
    const stamp = refresh(f)?.stamp;
    setUndo(() => send([item(f.app, { answers: before, stamp })]));
    say(value ? `${f.name}: ${WORD[value][0].toLowerCase()}` : "Answer taken back.");
  }
  out.delete(f.app); noting = null;
  if (saved) later[value === "unsure" ? "add" : "delete"](f.app);
  await loadStudents();
  if (!value || !saved) return again(f);
  const its = student.flags, at = its.findIndex(x => x.app === f.app), { app } = only;
  const rest = [...its.slice(at + 1), ...its.slice(0, at)].find(x => needs(x) && !later.has(x.app) && x.app !== f.app && (!app || x.kind === app));
  if (!rest && app) {   // the same app for every student, one after the other
    const s = nextStudent();
    if (s) return openStudent(s.id);
  }
  const next = !rest && asked && onward(value);
  if (!next) return choose(rest || null);
  const was = student;
  await openStudent(next.id);
  tellDone(was);
}
// The student to open by itself after the last answer. Nobody, if a part was not checked, because somebody must watch it.
function onward(value) {
  if (student.flags.some(f => !f.answer) || student.videos.some(v => v.state === "failed")) return null;
  if (only.unsure) return value === "unsure" ? null : nextStudent();
  return nextStudent(s => s.left);   // the doubts of a professor come last, and only when they ask for them
}
let telling;
function tellDone(s) {
  const n = w => s.flags.filter(f => f.answer === w).length, busy = s.videos.some(v => v.state !== "done");
  const what = [["confirmed", "confirmed"], ["dismissed", "dismissed"], ["unsure", OWNER ? "not sure" : "for the professor"]].filter(([w]) => n(w)).map(([w, word]) => `${n(w)} ${word}`).join(", ");
  show("gone", true);
  $("gone").firstChild.textContent = `${called(s)}${busy ? ", so far" : " is done"}: ${what}.`;
  $("gone").lastChild.onclick = () => { show("gone", false); run(async () => { await saveNotes(); await openStudent(s.id); choose(student.flags[0]); }); };
  clearTimeout(telling); telling = setTimeout(() => show("gone", false), 8000);
}
function again(f) {   // draw the flag as it is now
  current = refresh(f);
  if (current) { $("note").value = current.note; shot = Math.min(shot, current.pictures.length - 1); draw(); } else choose(null);
}
function leave(id) {
  const f = current, left = outs(f);
  if (!f || f.pictures.length < 2 || picking) return;
  if (!left.delete(id)) left.add(id);
  if (!["confirmed", "unsure"].includes(f.answer)) return draw();
  once(async () => {   // an answer that is given already changes at once
    const before = answersOf(f), none = left.size === f.pictures.length, answers = Object.fromEntries(f.pictures.map(p => [p.id, none ? "" : left.has(p.id) ? "dismissed" : f.answer]));
    const saved = await send([item(f.app, { answers, note: $("note").value, ...typed(), stamp: f.stamp })]);
    if (saved) { const stamp = refresh(f)?.stamp; setUndo(() => send([item(f.app, { answers: before, stamp })])); }
    if (saved && none) say("Nothing is left to confirm, so the answer was taken back.");
    if (!none || !saved) out.delete(f.app);
    await loadStudents();
    again(f);
  });
}
function startNote(i) {
  if (!current) return;
  if (current.pictures.length < 2) return $("note").focus();
  run(async () => {
    await saveNotes();
    picking = null;
    if (i !== shot) look(i);
    noting = current.pictures[i].id; $("timenote").value = current.pictures[i].note;
    draw(); $("timenote").focus();
  });
}
function closeNote() { run(async () => { await saveNotes(); noting = null; draw(); }); }
$("timeform").onsubmit = e => { e.preventDefault(); closeNote(); };
$("timenote").oninput = () => {
  const own = document.querySelector(`[data-own="${noting}"]`);
  if (own) { own.textContent = own.title = $("timenote").value; own.hidden = !$("timenote").value; }
};
$("note").onchange = $("timenote").onchange = () => run(async () => { await saveNotes(); if (current) draw(); });

// Two different things in one flag: some of its pictures become a flag of their own
async function apart(app, pictures, name, stamp) {   // the new flag's app, or "" if something changed meanwhile
  const got = await api(`/students/${student.id}/separate`, { app, pictures, name, stamp });
  student = got.student;
  if (!got.app) say(CHANGED, true);
  return got.app;
}
async function together(app, stamp) {
  const got = await api(`/students/${student.id}/putback`, { app, stamp });
  student = got.student;
  if (!got.app) say(CHANGED, true);
  return got.app;
}
function closeSet() { picking = null; $("setform").reset(); drawPictures(); }
$("separate").onclick = () => run(async () => { await saveNotes(); noting = null; picking = new Set(); $("setform").reset(); draw(); });
$("setcancel").onclick = closeSet;
$("setform").onsubmit = e => {
  e.preventDefault();
  once(async () => {
    if (!picking?.size || picking.size === current.pictures.length) return;
    await saveNotes();
    const f = current, before = answersOf(f), made = await apart(f.app, [...picking], $("setname").value, f.stamp);
    out.delete(f.app); picking = null; $("setform").reset();
    await loadStudents();
    if (!made) return again(f);
    const { stamp } = student.flags.find(x => x.app === made);
    // Taking it back: only for an app's own flag. A set of a set goes back to the app, not to the set.
    setUndo(f.set ? null : async () => await together(made, stamp) && send([item(f.app, { answers: before, note: f.note })]));
    say("Separate flag made.");
    choose(refresh({ app: made }));
  });
};
$("putback").onclick = () => once(async () => {
  await saveNotes();
  const f = current, home = student.flags.find(x => x.app === f.kind), name = f.name.slice(f.of.length + 2), kept = home && answersOf(home);
  const app = await together(f.app, f.stamp);
  out.delete(f.app); out.delete(f.kind);
  await loadStudents();
  if (!app) return again(f);
  const { stamp } = student.flags.find(x => x.app === app);
  setUndo(home && (async () => {
    const made = await apart(app, f.pictures.map(p => p.id), name, stamp);
    return made && send([item(app, { answers: kept, note: home.note }), item(made, { answers: answersOf(f), note: f.note })]);
  }));
  say("Put back.");
  choose(refresh({ app }));
});
async function undoLast() {
  if (!undo) return;
  const { id, back } = undo, app = current?.app;
  if (student.id !== id) await openStudent(id);
  const was = new Map(student.flags.map(f => [f.app, f.stamp]));
  setUndo(null);
  const done = await back();
  if (done) say("Undone.");
  out = new Map(); current = picking = noting = null;
  await loadStudents();
  choose(student.flags.find(f => was.get(f.app) !== f.stamp) || student.flags.find(f => f.app === app) || firstFlag());
}

// One action at a time, in order. A second answer is ignored until the next flag is on screen.
let queue = Promise.resolve();
function run(action) {
  waiting++; actions++;
  return queue = queue.then(action).catch(e => say(e.message, true)).finally(() => { waiting--; });
}
function once(action) {
  if (answering || !current) return;
  answering = true;
  run(action).finally(() => { answering = false; });
}
for (const b of document.querySelectorAll(".answers button")) b.onclick = () => once(() => answer(b.dataset.answer));
$("clear").onclick = () => once(() => answer(""));
$("undo").onclick = () => run(async () => { await saveNotes(); await undoLast(); });
$("search").oninput = drawStudents;
$("order").onchange = () => { drawStudents(); if (student) drawFinished(); };
const filter = () => run(async () => {
  drawStudents();
  if (!student) return;
  await saveNotes();
  if (matches(students.find(s => s.id === student.id) || student)) return choose(firstFlag());
  const s = ordered().find(matches);
  if (s) await openStudent(s.id); else choose(null);
});
for (const b of document.querySelectorAll("[data-show]")) b.onclick = () => { showing = b.dataset.show; filter(); };
$("showall").onclick = () => { only = { app: "", unsure: false }; filter(); };
const list = open => {
  document.documentElement.dataset.list = open ? "open" : "closed";
  if (innerWidth >= 800) try { localStorage.setItem("list", open ? "open" : "closed"); } catch { /* it works without */ }
};
$("openlist").onclick = () => { list(true); $("search").focus(); };
$("closelist").onclick = () => { list(false); $("openlist").focus(); };
$("help").onclick = () => $("helpbox").showModal();
$("closehelp").onclick = () => $("helpbox").close();
$("helpbox").onclick = e => { if (e.target === $("helpbox")) $("helpbox").close(); };

function stepFlag(by) {
  const its = student.flags, i = its.findIndex(f => f.app === current?.app), next = i < 0 ? its[0] : its[i + by];
  if (next) choose(next);
}
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || $("helpbox").open) return;
  const on = e.target, key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (on.id === "note") { if (key === "Escape" || key === "Enter") on.blur(); return; }
  if (key === "Escape") {
    if (on.id === "timenote") return closeNote();
    if (on.id === "marknote") return closeMark();
    if (picking) return closeSet();
    if (!$("allflags").hidden) { openAll(false); return $("allbutton").focus(); }
    if (on.id === "search") { on.value = ""; drawStudents(); on.blur(); }
    return;
  }
  if (on.id === "wide" && (key === "ArrowLeft" || key === "ArrowRight")) { e.preventDefault(); return widen($("list").offsetWidth + (key === "ArrowRight" ? 20 : -20)); }
  if (on.id === "size" && (key === "ArrowUp" || key === "ArrowDown")) { e.preventDefault(); return resize(video.clientHeight + (key === "ArrowUp" ? -20 : 20)); }
  if (on.matches("select, input") || on.matches("button, summary") && (key === " " || key === "Enter") || on.matches("a") && key === "Enter") return;
  if (key === "?") { e.preventDefault(); return $("helpbox").showModal(); }
  if (!student) return;
  const keys = {
    c: () => once(() => answer("confirmed")), d: () => once(() => answer("dismissed")), s: () => once(() => answer("unsure")),
    l: () => current && leave(current.pictures[shot].id), n: () => startNote(shot), m: openMark, u: () => $("undo").click(), " ": toggle,
    ArrowUp: () => run(async () => { await saveNotes(); stepFlag(-1); }), ArrowDown: () => run(async () => { await saveNotes(); stepFlag(1); }),
    ArrowLeft: () => run(async () => { await saveNotes(); look(shot - 1); }), ArrowRight: () => run(async () => { await saveNotes(); look(shot + 1); }),
    Enter: () => { if (!current) (["next", "others", "doubts"].map($).find(b => !b.hidden))?.click(); },
  };
  if (!keys[key]) return;
  e.preventDefault(); e.stopPropagation();   // the player has its own arrow and space keys
  if (!e.repeat || key.startsWith("Arrow")) keys[key]();
}, true);
// After a mouse click, Space should play the video and not press the same button again.
document.addEventListener("click", e => {
  // The page may have been drawn again by now, with the focus on the new copy of the button.
  if (e.detail && e.target.closest("button, a")) document.activeElement?.closest("button, a")?.blur();
});

// New results appear while the check goes on. Whatever the reviewer does in the meantime goes first.
setInterval(async () => {
  if (waiting) return;
  const at = actions;
  try {
    const all = await api(`/exams/${EXAM}/students`);
    const got = student && await api(`/students/${student.id}`);
    if (at !== actions) return;
    const news = JSON.stringify(all) !== JSON.stringify(students);
    if (news) { students = all; drawStudents(); }
    if (!got || JSON.stringify(got) === JSON.stringify(student)) { if (news && student) drawFinished(); return; }
    const seen = current?.pictures[shot]?.id, was = current;
    student = got;
    if (!was) return choose(null);
    current = refresh(was);
    if (!current) return choose(firstFlag());
    if ($("note").value === was.note) $("note").value = current.note;
    if (noting && !current.pictures.some(p => p.id === noting)) noting = null;
    shot = Math.max(0, current.pictures.findIndex(p => p.id === seen));
    draw();
  } catch (e) { say(e.message, true); }
}, EVERY);

run(async () => {
  const asked = new URLSearchParams(location.search), id = location.hash.slice(1);
  const wanted = asked.get("show");
  showing = { all: "all", found: "found", confirmed: "found" }[wanted] || "left";
  only.unsure = wanted === "unsure";
  await loadStudents();
  if (students.some(s => Object.keys(s.apps).some(app => app.split("/")[0] === asked.get("app")))) { only.app = asked.get("app"); drawStudents(); }
  const first = students.find(s => s.id === id) || ordered().find(matches) || ordered().find(s => s.flags) || ordered()[0];
  if (first) await openStudent(first.id);
  else $("empty").textContent = "No students are assigned to you yet.";
});
