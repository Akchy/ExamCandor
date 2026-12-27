"use strict";
// How often the check looks at the screen, and about how long that takes. The server makes all the numbers. See every.html.
{
  const at = id => document.getElementById(id), short = text => text.replace("about ", "≈ ").replace(" hours", " h").replace(" minutes", " min").replace(" to ", "–");
  let chosen = null, size = null, comparing = false;   // what was picked here. The other steps put the server's page in again, which may be older

  function marks(box, input, values, words) {
    box.replaceChildren(...values.map((value, i) => {
      const b = document.createElement("button");
      b.type = "button"; b.tabIndex = -1; b.disabled = input.disabled;
      b.style.left = `${100 * i / (values.length - 1)}%`;
      b.classList.toggle("on", String(value) === input.value);
      b.append(...words[i].map(w => Object.assign(document.createElement("span"), { textContent: w })));
      b.addEventListener("click", () => { input.value = value; for (const kind of ["input", "change"]) input.dispatchEvent(new Event(kind, { bubbles: true })); });
      return b;
    }));
  }

  function draw() {
    const { kept, limit, exam, students } = JSON.parse(at("often").dataset.compare), all = Object.keys(kept), sizes = Object.keys(students);
    const s = at("seconds").value, n = sizes[at("howmany").value], its = comparing ? students[n] : exam;   // its: null without recordings
    at("others").hidden = !comparing;
    at("comparebutton").textContent = comparing ? "Back to this exam" : "Compare other numbers of students";
    at("comparebutton").setAttribute("aria-expanded", comparing);
    marks(at("secondmarks"), at("seconds"), all, all.map(x => [`${x} s`, ...(its ? [short(its.takes[x])] : [])]));
    marks(at("howmanymarks"), at("howmany"), sizes.map((_, i) => i), sizes.map(x => [x]));
    for (const e of document.querySelectorAll("#start .seconds")) e.textContent = s;
    if (exam) for (const e of document.querySelectorAll("#start .takes")) e.textContent = exam.takes[s];   // always this exam, also while comparing
    at("howmanyis").textContent = n;
    at("seconds").setAttribute("aria-valuetext", `${s} seconds${its ? `, ${its.takes[s]}` : ""}`);
    at("howmany").setAttribute("aria-valuetext", `${n} students`);
    at("about").textContent = comparing ? `Comparing: ${n} students, one picture every ${s} seconds` : exam ? `This exam: ${at("often").dataset.counted}` : "This exam has no recordings yet";
    at("takes").textContent = its ? its.takes[s].replace("about", "About") : "Add them to see the time";
    at("kept").textContent = kept[s] < 100 ? `Finds less: about ${kept[s]}% of the flags raised at 5 seconds would still be found.` : "The most thorough choice.";
    at("fits").hidden = !its;
    if (its) at("fits").textContent = its.fits ? `Every ${its.fits} seconds is the most thorough choice that takes at most ${limit} hours for ${comparing ? `${n} students` : "this exam"}.` : `Every choice takes more than ${limit} hours for this exam.`;
  }

  function begin() {
    if (!at("often")) return;   // the exam is not made yet
    const sizes = Object.keys(JSON.parse(at("often").dataset.compare).students).map(Number), n = Number(at("howmany").dataset.students);
    at("howmany").value = size ?? sizes.reduce((best, x, i) => Math.abs(x - n) < Math.abs(sizes[best] - n) ? i : best, 0);   // begin near this exam
    if (chosen && !at("seconds").disabled) at("seconds").value = chosen;
    draw();
  }

  document.addEventListener("click", e => {
    if (e.target.id !== "comparebutton") return;
    comparing = !comparing; size = null;
    begin();
  });
  document.addEventListener("input", e => {
    if (e.target.id === "seconds") chosen = e.target.value;
    else if (e.target.id === "howmany") size = e.target.value;
    else return;
    draw();
  });
  document.addEventListener("change", async e => {   // the start button sends it too, so a lost connection here loses nothing
    if (e.target.id !== "seconds") return;
    const res = await fetch(`/exams/${at("often").dataset.exam}/every`, { method: "POST", body: new URLSearchParams({ every: e.target.value }) }).catch(() => null);
    complain(res?.ok ? "" : "The time between pictures could not be saved. Reload the page and try again.");
  });
  document.addEventListener("steps", begin);
  begin();
}
