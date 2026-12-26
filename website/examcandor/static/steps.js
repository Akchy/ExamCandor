"use strict";
// A new exam. The steps are saved without leaving the page, because leaving it would break off the upload. After each step
// the server's own page is fetched and its parts are put in here, so this script never has to know what they say.
const $ = id => document.getElementById(id), went = new Set();
let going = false;   // is an upload running? See upload.js

class Refused extends Error {}
const read = text => new DOMParser().parseFromString(text, "text/html");

function complain(text) { $("stepsays").textContent = text; $("stepsays").hidden = !text; if (text) $("stepsays").scrollIntoView({ block: "center" }); }

// Put the server's page in this one. parts: the steps to replace. Without it, what is being typed in the others stays.
function show(page, parts) {
  if (!page.querySelector(".steps")) return false;
  document.title = page.title;
  $("examtitle").textContent = page.getElementById("examtitle").textContent;
  document.querySelector(".steplist").replaceWith(page.querySelector(".steplist"));
  if (!$("deletelink") && page.getElementById("deletelink")) document.querySelector(".steps > .side").append(page.getElementById("deletelink"));
  if ($("folders") && page.getElementById("folders")) $("folders").replaceWith(page.getElementById("folders"));   // its buttons know the exam's address
  for (const id of ["allowed", "reviewers", "start"]) {
    const its = page.getElementById(id), old = $(id);
    if (!its) continue;
    if (!old) document.querySelector(".stepbody").append(its);
    else if (parts.includes(id)) old.replaceWith(its);
  }
  for (const id of went) {   // a step that was saved is done, also if nothing was changed in it
    const mark = document.querySelector(`#tab-${id} i`);
    if (mark && !mark.classList.contains("done")) { mark.classList.add("done"); mark.textContent = "✓"; }
  }
  document.dispatchEvent(new Event("steps"));
  return true;
}

async function send(form, button) {
  const body = new URLSearchParams(new FormData(form, button)), res = await fetch(button?.hasAttribute("formaction") ? button.formAction : form.action, { method: "POST", headers: { Accept: "text/html" }, body }).catch(() => null);
  if (!res) throw new Refused("The connection was lost. Try again.");
  const page = read(await res.text()), at = new URL(res.url);
  if (at.pathname === "/login" || res.status === 401) throw new Refused("You are logged out. Log in again in another tab, then try again here.");
  if (!res.ok) throw new Refused(page.querySelector("main p")?.textContent || "That did not work.");
  return { page, at: at.pathname };
}

// The exam is made when its folder is sent or the first step is done, whatever comes first.
let making = null;
function make() {
  if ($("upload").dataset.exam) return Promise.resolve();
  return making ||= (async () => {
    location.hash = "recordings";
    if (!$("first").reportValidity()) throw new Refused("Give the exam a name first.");
    const { page, at } = await send($("first"));
    $("upload").dataset.exam = page.getElementById("upload").dataset.exam;
    $("first").replaceWith(page.getElementById("first"));
    history.replaceState(null, "", `${at}#recordings`);
    show(page, []);
  })().finally(() => { making = null; });
}

// A folder on the server. If the exam is not made yet, this makes it, also without a name.
async function use(form, button) {
  if (going || making) throw new Refused("The upload has begun already.");
  const sent = send(form, button);
  button.disabled = true;
  const { page, at } = await sent;
  for (const id of ["first", "upload"]) $(id).replaceWith(page.getElementById(id));
  history.replaceState(null, "", `${at}#recordings`);
  show(page, ["start"]);
  $("firstnext").focus();
}

document.addEventListener("submit", async e => {
  const form = e.target, button = e.submitter;
  if (!("step" in form.dataset) ) return;   // the others may leave the page
  e.preventDefault();
  complain("");
  try {
    if (button?.name === "folder") return await use(form, button);
    const draft = !$("upload").dataset.exam, sent = draft ? make() : send(form, button);
    if (button) button.disabled = true;   // only now: the value of a button that is off is not sent
    if (draft) await sent;
    else {
      const { page, at } = await sent, id = form.closest(".tab").id;
      if (["allowed", "reviewers"].includes(id)) went.add(id);
      if (!show(page, [id, "start"])) { going = false; location.href = at; return; }   // the check has begun
    }
    if (form.dataset.step) location.hash = form.dataset.step;
  } catch (exc) {
    if (!(exc instanceof Refused)) throw exc;
    complain(exc.message);
  } finally { if (button) button.disabled = false; }
});
