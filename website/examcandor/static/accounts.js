"use strict";
// Every box is also a page of its own, so all of this works without the script. With it, a box opens over the list.
{
  const $ = id => document.getElementById(id);

  // Usernames in use, as a hash set: each key press is one lookup, without asking the server. The server checks again on saving.
  const used = new Set($("usernames")?.dataset.names.split(" "));
  function free(want) {   // sam.whitlock, or sam.whitlock1, sam.whitlock2 and so on
    let name = want;
    for (let i = 1; used.has(name); i++) name = want.slice(0, 40 - String(i).length) + i;
    return name;
  }
  function check(field, mine) {   // mine: the username of the person whose details are open
    const name = field.value.trim().toLowerCase(), at = $("check");
    const wrong = name && !/^[a-z0-9][a-z0-9._-]{2,39}$/.test(name), taken = name !== mine && used.has(name);
    at.classList.toggle("bad", wrong || taken);
    at.textContent = !name || name === mine ? "" : wrong ? "3 to 40 letters, numbers, dots, dashes or underscores" : taken ? "Not available" : "✓ Available";
    field.setCustomValidity(wrong || taken ? at.textContent : "");
    if (!taken) return;
    const use = document.createElement("button");
    use.type = "button";
    use.textContent = `Use ${free(name)}`;
    use.onclick = () => { field.value = free(name); field.dispatchEvent(new Event("input", { bubbles: true })); field.focus(); };
    at.append(use);
  }
  function shut(box) {
    box.remove();
    if (/^\/accounts\/./.test(location.pathname)) history.replaceState(null, "", "/accounts");
  }
  function ready(box) {
    box.removeAttribute("open");
    box.showModal();
    box.addEventListener("close", () => shut(box));   // the Escape key
    const add = box.querySelector("#newperson"), gone = box.querySelector("#removeperson"), edit = box.querySelector("#editperson");
    if (add) {
      const { name, username } = add.elements;   // "name" is the field, not the form's own name
      let own = username.value !== "";
      username.addEventListener("input", () => { own = username.value !== ""; check(username); });
      name.addEventListener("input", () => {
        if (own) return;
        username.value = free(name.value.normalize("NFD").toLowerCase().replace(/[^a-z0-9 -]/g, "").trim().split(/ +/).join(".").slice(0, 40));
        check(username);
      });
      check(username);
    }
    if (edit) {
      const { username } = edit.elements, look = () => check(username, edit.dataset.username);
      username.addEventListener("input", look);
      look();
    }
    if (gone) {
      const { username, heir } = gone.elements, button = gone.querySelector("button.bad"), left = !gone.querySelector("[value=left]");
      const check = () => {
        const erase = gone.querySelector("[name=why]:checked")?.value === "erased", stuck = erase && heir && !heir.value;
        if ($("needsheir")) $("needsheir").hidden = !stuck;
        if (stuck) gone.querySelector(".error:not(#needsheir)")?.remove();   // it would say the same
        if (!left) button.textContent = erase ? button.dataset.erased : button.dataset.left;
        button.disabled = stuck || username.value.trim().toLowerCase() !== gone.dataset.username;
      };
      gone.addEventListener("input", check);
      check();
    }
  }

  document.addEventListener("click", async e => {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const close = e.target.closest("[data-close]"), link = e.target.closest("[data-box]");
    if (close) { e.preventDefault(); shut(close.closest("dialog")); }
    if (!link) return;
    e.preventDefault();
    try {
      const res = await fetch(link.href), box = new DOMParser().parseFromString(await res.text(), "text/html").querySelector("dialog");
      if (!res.ok || !box) throw new Error();
      document.querySelector("dialog")?.remove();
      document.querySelector("main").append(document.adoptNode(box));
      ready(box);
    } catch { location.href = link.href; }
  });

  const filter = () => {
    const words = $("find").value.toLowerCase().split(/\s+/), role = $("role").value;
    let some = false;
    for (const row of document.querySelectorAll("#people [data-find]")) {
      row.hidden = role && row.dataset.role !== role || !words.every(w => row.dataset.find.includes(w));
      some ||= !row.hidden;
    }
    $("nobody").hidden = some;
  };
  $("find")?.addEventListener("input", filter);
  $("role")?.addEventListener("input", filter);

  const box = document.querySelector("dialog"), said = document.querySelector(".said");
  if (box) ready(box);
  if (said) {
    history.replaceState(null, "", location.pathname + (/[?&]former=1/.test(location.search) ? "?former=1" : ""));
    setTimeout(() => said.remove(), 6000);
  }
}
