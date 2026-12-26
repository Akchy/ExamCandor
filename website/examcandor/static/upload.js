"use strict";
// Sends the exam's folder. It belongs to the page of a new exam, and comes after steps.js.
const VIDEO = /\.(mp4|m4v|mov|webm|mkv|avi)$/i, PIECE = 16 * 2 ** 20, AT_ONCE = 3;
let total = 0, sent = 0, begun = 0, sentBefore = 0;

const wait = ms => new Promise(r => setTimeout(r, ms));
const size = n => n >= 1e8 ? `${(n / 1e9).toFixed(1)} GB` : `${(n / 1e6).toFixed(1)} MB`;
function say(text, bad) {
  $("message").textContent = text; $("message").className = bad ? "error" : "";
  const short = bad ? "Upload: there is a problem" : `Uploading, ${total ? Math.floor(100 * sent / total) : 0}%`;   // also seen in the other steps
  for (const x of document.querySelectorAll("[data-up]")) { x.textContent = short; x.classList.toggle("error", Boolean(bad)); }
}

// Ask until there is an answer: a lost connection, a restart or a login that ran out only makes the upload wait.
async function ask(path, options) {
  for (let tries = 0; ; tries++) {
    let why = "The connection was lost, or a file cannot be read.";
    try {
      const res = await fetch(path, { ...options, headers: { Accept: "application/json", ...options.headers } });
      if (res.ok || res.status === 409) return await res.json();
      if (res.status === 401) why = "You are logged out. Log in again in another tab.";
      else if (res.status < 500) throw new Refused((await res.json().catch(() => ({}))).error || "The server refused this.");
      else why = "The server has a problem.";
    } catch (e) { if (e instanceof Refused) throw e; }
    say(`${why} Trying again by itself. Keep this page open.`, true);
    await wait(Math.min(30, 2 ** tries) * 1000);
  }
}
const post = (path, body) => ask(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function draw() {
  $("bar").value = total ? sent / total : 1;
  const speed = (sent - sentBefore) / ((Date.now() - begun) / 1000), left = speed > 0 ? (total - sent) / speed / 60 : 0;
  say(`${size(sent)} of ${size(total)}` + (Date.now() - begun > 10000 && left ? `, about ${left >= 90 ? `${(left / 60).toFixed(1)} hours` : `${Math.ceil(left)} min`} left` : ""));
}
async function sendFile(file, id, at) {
  do {
    const res = await ask(`/videos/${id}/part?at=${at}`, { method: "PUT", headers: { "Content-Type": "application/octet-stream" },
      body: file.slice(at, at + PIECE) });
    sent += res.received - at;   // after a lost answer, the server may have more than we thought
    at = res.received;
    draw();
  } while (at < file.size);
}

if ($("folder")) $("folder").onchange = () => {
  if (going || !$("folder").files.length) return;
  const all = [...$("folder").files], videos = all.filter(f => VIDEO.test(f.name) && !f.webkitRelativePath.split("/").some(p => p.startsWith(".")));
  const good = videos.filter(f => f.webkitRelativePath.split("/").length > 2);
  const students = new Set(good.map(f => f.webkitRelativePath.split("/")[1])), loose = videos.length - good.length;
  $("found").textContent = good.length ? `${students.size} students, ${good.length} videos, ${size(good.reduce((n, f) => n + f.size, 0))}. Check that these numbers are right.`
    : "No videos were found inside student folders. Choose the folder that contains one folder per student.";
  $("loose").textContent = loose ? `${loose} videos are not inside a student's folder and will be left out.` : "";
  $("chooser").hidden = true;
  $("files").hidden = false;
  $("send").hidden = !good.length;
  $("send").onclick = () => start(good);
};

async function refresh(exam) {
  const res = await fetch(`/exams/${exam}/setup`, { headers: { Accept: "text/html" } }).catch(() => null), page = res?.ok && read(await res.text());
  return page && show(page, ["start"]) ? page : null;
}

async function start(files) {
  if (going) return;
  going = true;
  $("send").disabled = $("folder").disabled = true;
  complain("");
  for (const id of ["onserver", "fromhere"]) if ($(id)) $(id).hidden = true;
  if ($("cancel")) $("cancel").disabled = true;
  try {
    await make();
    const exam = $("upload").dataset.exam;
    $("send").hidden = $("another").hidden = true;
    $("bar").hidden = $("keepopen").hidden = false;
    say("Sending the list of videos.");
    const at = await post(`/exams/${exam}/upload`, { videos: files.map(f => ({ path: f.webkitRelativePath.split("/").slice(1).join("/"), bytes: f.size })) });
    total = files.reduce((n, f) => n + f.size, 0);
    sent = sentBefore = at.reduce((n, v) => n + v.received, 0);
    begun = Date.now();
    await refresh(exam);   // the other steps now know that the recordings are on their way
    draw();
    const waiting = files.map((f, i) => [f, at[i].id, at[i].received, at[i].complete]).filter(v => !v[3]).reverse();
    let refused = null;
    await Promise.all(Array.from({ length: AT_ONCE }, async () => {
      while (waiting.length && !refused) await sendFile(...waiting.pop()).catch(e => { refused = e; });
    }));
    if (refused) throw refused;
    const { checking } = await post(`/exams/${exam}/upload/end`, {});
    going = false;
    if (checking) location.href = `/exams/${exam}`;
    else { const page = await refresh(exam); if (page) $("upload").replaceWith(page.getElementById("upload")); }
  } catch (e) {
    going = false;
    if (!total) for (const id of ["onserver", "fromhere"]) if ($(id)) $(id).hidden = false;   // nothing was sent yet
    $("send").disabled = $("folder").disabled = $("send").hidden = $("another").hidden = false;
    if ($("cancel")) $("cancel").disabled = false;
    say(e.message, true);
  }
}
document.addEventListener("steps", () => { if (going && total) draw(); });   // the server's page does not know that it is running
addEventListener("beforeunload", e => { if (going) e.preventDefault(); });
