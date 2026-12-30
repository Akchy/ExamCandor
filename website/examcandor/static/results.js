"use strict";
// The professor's results: the recording of one student, and its size
{
  const $ = id => document.getElementById(id), outcome = $("outcome"), screen = $("screen"), video = $("video"), line = $("line"), sizer = $("sizer"), LEAD = 5;
  const videos = JSON.parse(screen.dataset.videos), whole = Math.max(1, ...videos.map(v => v.start + v.length));
  const clock = t => { t = Math.max(0, Math.floor(t)); return `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`; };
  const times = [...document.querySelectorAll("#finds [data-at]")].map(button => ({ button, at: Number(button.dataset.at), length: Number(button.dataset.length) })).sort((a, b) => a.at - b.at);

  // The recording is asked for only when somebody plays it, or the log would say it was watched. Until then there is a picture.
  let part = -1, wanted = null;   // the number of the video in the player, and where a video that is loading will begin
  const now = () => part < 0 ? 0 : videos[part].start + (wanted ?? video.currentTime);
  function tick() {
    const t = now(), on = times.find(x => t >= x.at && t < x.at + Math.max(x.length, 10)) ?? times.find(x => t >= x.at - LEAD - 1 && t < x.at);
    $("now").textContent = `${clock(t)} of ${clock(whole)}`; line.querySelector("i").style.left = `${t / whole * 100}%`;
    screen.classList.toggle("playing", !video.paused); $("play").setAttribute("aria-label", video.paused ? "Play" : "Pause");
    for (const x of times) x.button.setAttribute("aria-current", x === on);
    const says = on?.button.closest(".find").querySelector(".says");
    if (says) says.textContent = on.button.dataset.says;   // the words follow the moment
  }
  function go(t, play = true, lead = 0) {   // lead: begin so much earlier, but in the same video
    if (!videos.length) return tick();
    const n = Math.max(0, videos.findLastIndex(v => v.start <= t)), at = Math.max(0, Math.min(t - videos[n].start, videos[n].length - .1) - lead);
    $("broken").hidden = true;
    if (n === part && wanted === null) video.currentTime = at;
    else { wanted = at; if (n !== part) { part = n; video.src = `/videos/${videos[n].id}`; } }
    if (play) video.play().catch(() => {});
    tick();
  }
  video.onloadedmetadata = () => { video.currentTime = Math.min(wanted ?? 0, Math.max(0, video.duration - .1)); wanted = null; tick(); };
  video.onerror = () => { $("broken").hidden = false; };
  video.onended = () => { if (part + 1 < videos.length) go(videos[part + 1].start); };
  for (const e of ["timeupdate", "seeked", "play", "pause"]) video.addEventListener(e, tick);
  $("play").onclick = video.onclick = () => video.paused ? video.play().catch(() => {}) : video.pause();
  $("full").onclick = () => document.fullscreenElement ? document.exitFullscreen() : screen.requestFullscreen().catch(() => {});
  for (const x of times) {
    const b = document.createElement("button");
    b.type = "button"; b.className = x.button.className; b.title = `${x.button.closest(".find").querySelector("b").textContent} at ${clock(x.at)}`; b.setAttribute("aria-label", `Play ${b.title}`);
    b.style.left = `${x.at / whole * 100}%`; b.style.width = `${x.length / whole * 100}%`;
    b.onclick = x.button.onclick = () => go(x.at, true, LEAD);
    line.append(b);
  }
  line.onclick = e => { if (!e.target.closest("button")) { const b = line.getBoundingClientRect(); go((e.clientX - b.left) / b.width * whole, !video.paused); } };
  go(times[0]?.at ?? 0, false, LEAD);

  // The size. 0 is the usual one. It is kept in this browser, also for the next student.
  const LIST = 244, SIDE = 226, main = document.querySelector("main");   // the list with its gap, and the least room beside the recording
  let wide = 0;
  try { wide = Number(localStorage.getItem("recording")) || 0; } catch { /* it works without */ }
  function room() {   // col: from the list to the edge. beside: the most with what was found beside it. most: all of it still fits in the window
    const pad = getComputedStyle(main), col = Math.min(1240, main.parentElement.clientWidth - $("menu").offsetWidth) - parseFloat(pad.paddingLeft) - parseFloat(pad.paddingRight) - LIST;
    return { col, beside: col - SIDE, most: Math.max(col + 40, (innerHeight - 250) * 16 / 9) };
  }
  function size(w = wide, keep = false) {
    const { col, beside, most } = room(), big = w > col + 24, mid = w > 0 && !big && w > beside + 50;
    const px = Math.round(Math.max(340, Math.min(beside, w)));
    outcome.classList.toggle("big", big); outcome.classList.toggle("mid", mid); outcome.style.setProperty("--most", `${Math.round(most)}px`);
    if (w && !big && !mid) { outcome.style.setProperty("--rec", `${px}px`); outcome.style.setProperty("--rest", "1fr"); } else { outcome.style.removeProperty("--rec"); outcome.style.removeProperty("--rest"); }
    sizer.setAttribute("aria-valuenow", Math.round(screen.offsetWidth));
    if (!keep) return;
    wide = !w ? 0 : big ? 9999 : mid ? Math.round(col) : px;
    try { if (wide) localStorage.setItem("recording", wide); else localStorage.removeItem("recording"); } catch { /* it works without */ }
  }
  sizer.onpointerdown = e => {
    if (e.button) return;
    e.preventDefault(); sizer.setPointerCapture(e.pointerId); sizer.classList.add("held"); document.body.classList.add("resizing");
    const from = e.clientX, w = outcome.classList.contains("big") ? room().col + 100 : screen.offsetWidth;   // from the biggest size, a short drag is enough
    sizer.onpointermove = m => { if (Math.abs(m.clientX - from) > 3) size(w + m.clientX - from, true); };
    sizer.onpointerup = sizer.onpointercancel = () => { sizer.onpointermove = null; sizer.classList.remove("held"); document.body.classList.remove("resizing"); };
  };
  sizer.ondblclick = () => size(0, true);
  sizer.onkeydown = e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const more = e.key === "ArrowRight", { col, beside } = room(), w = screen.offsetWidth;
    size(outcome.classList.contains("big") ? (more ? 9999 : col) : outcome.classList.contains("mid") ? (more ? 9999 : beside) : more && w >= beside - 1 ? col : w + (more ? 30 : -30), true);
  };
  addEventListener("resize", () => size());
  new ResizeObserver(() => size()).observe($("menu"));
  size();

  // The note can be saved alone, once it was changed
  const note = $("note"), only = () => { $("savenote").hidden = note.value === note.defaultValue; };
  note.addEventListener("input", only); only();

  // The next student: the list and the page are where they were useful
  const current = document.querySelector(".names [aria-current]"), names = current.closest("ul");
  names.scrollLeft = current.offsetLeft - 12;   // on a phone the list is one row
  names.scrollTop = current.offsetTop - names.clientHeight / 3;
  if (new URLSearchParams(location.search).has("student") && outcome.matches(".mid, .big") && !document.querySelector("dialog")) $("title").scrollIntoView();
}
