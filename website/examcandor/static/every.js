"use strict";
// How often the check looks at the screen, and about how long that takes. The server makes all the numbers. See every.html.
{
  const at = id => document.getElementById(id);
  let chosen = null, size = null;   // what was picked here. The other steps put the server's page in again, which may be older

  function marks(box, input, values, words) {
    if (!box.children.length) box.append(...values.map((value, i) => {
      const b = document.createElement("button");
      b.type = "button"; b.tabIndex = -1; b.disabled = input.disabled;
      b.style.left = `${100 * i / (values.length - 1)}%`;
      b.append(...words[i].map(() => document.createElement("span")));
      b.addEventListener("click", () => { input.value = value; for (const kind of ["input", "change"]) input.dispatchEvent(new Event(kind, { bubbles: true })); });
      return b;
    }));
    [...box.children].forEach((b, i) => {
      words[i].forEach((w, n) => { b.children[n].textContent = w; });
      b.classList.toggle("on", String(values[i]) === input.value);
    });
  }

  function draw() {
    const box = at("often"), compare = JSON.parse(box.dataset.compare), all = Object.keys(compare), sizes = Object.keys(compare[all[0]].hours);
    const s = at("seconds").value, n = sizes[at("howmany").value], { kept, hours } = compare[s];
    marks(at("secondmarks"), at("seconds"), all, all.map(x => [`${x} s`, `≈ ${compare[x].hours[n]} h`]));
    marks(at("howmanymarks"), at("howmany"), sizes.map((_, i) => i), sizes.map(x => [x]));
    for (const e of document.querySelectorAll("#start .seconds")) e.textContent = s;
    for (const e of document.querySelectorAll("#start .takes")) e.textContent = JSON.parse(box.dataset.takes)[s];
    at("howmanyis").textContent = n;
    at("seconds").setAttribute("aria-valuetext", `${s} seconds, about ${hours[n]} hours`);
    at("howmany").setAttribute("aria-valuetext", `${n} students`);
    at("comparing").textContent = `${n} students, one picture every ${s} seconds`;
    at("about").textContent = `About ${hours[n]} hours`;
    at("kept").textContent = kept < 100 ? `Finds less: about ${kept}% of the flags raised at 5 seconds would still be found.` : "The most thorough choice.";
  }

  function begin() {
    if (!at("often")) return;   // the exam is not made yet
    const many = at("howmany"), sizes = Object.keys(Object.values(JSON.parse(at("often").dataset.compare))[0].hours).map(Number), n = Number(many.dataset.students);
    const near = sizes.reduce((best, x, i) => Math.abs(x - n) < Math.abs(sizes[best] - n) ? i : best, 0);
    many.value = size ?? near;
    if (chosen && !at("seconds").disabled) at("seconds").value = chosen;
    draw();
  }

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
