"use strict";
// The admin's list of exams: searching, and saying it when an exam that was just removed is really gone.
{
  const find = document.getElementById("findexam"), then = document.querySelector(".undo")?.dataset;
  find?.addEventListener("input", () => {
    const words = find.value.toLowerCase().split(/\s+/);
    let some = false;
    for (const row of document.querySelectorAll(".allexams [data-find]")) {
      row.hidden = !words.every(w => row.dataset.find.includes(w));
      some ||= !row.hidden;
    }
    document.getElementById("noexam").hidden = some;
  });
  if (then?.then) setTimeout(() => { if (!document.querySelector("dialog") && !find?.value) location.replace(then.then); }, then.wait * 1000);
}
