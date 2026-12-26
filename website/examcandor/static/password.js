"use strict";
// Password fields: an eye button that shows what was typed, and for a new password the list of rules, which ticks off while
// typing. The server checks the same rules (accounts.py).
{
  const eyes = [...document.querySelectorAll("[data-eye]")];
  const look = (eye, show) => {
    const field = document.getElementById(eye.dataset.eye), at = field.selectionStart, text = show ? "Hide the password" : "Show the password";
    field.type = show ? "text" : "password";
    field.setSelectionRange(at, at);
    eye.classList.toggle("shown", show);
    eye.title = text;
    eye.setAttribute("aria-label", text);
  };
  for (const eye of eyes) {
    eye.hidden = false;   // without this script there is no button
    eye.addEventListener("click", () => look(eye, !eye.classList.contains("shown")));
    eye.form.addEventListener("submit", () => look(eye, false));   // so that the browser never keeps it as ordinary text
  }

  const list = document.getElementById("rules");
  if (list) {
    const { new: first, again, username } = list.closest("form").elements, same = document.getElementById("same");
    const rules = {
      length: s => [...s].length >= +list.dataset.shortest,
      letters: s => /\p{Lu}/u.test(s) && /\p{Ll}/u.test(s),
      number: s => /[0-9]/.test(s),
      symbol: s => /[^\p{L}\p{N}]/u.test(s),
      username: s => { const name = username.value.trim().toLowerCase(); return s !== "" && !(name && s.toLowerCase().includes(name)); },
    };
    const check = () => {
      const s = first.value, equal = s === again.value;
      let all = true;
      for (const li of list.children) {
        const met = rules[li.dataset.rule](s);
        li.classList.toggle("met", met);
        all &&= met;
      }
      first.setCustomValidity(all ? "" : "The password does not meet every point in the list yet.");
      again.setCustomValidity(equal ? "" : "The two passwords are not the same.");
      same.className = `hint ${equal ? "good" : "bad"}`;
      same.textContent = !again.value ? "" : equal ? "✓ The same" : s.startsWith(again.value) ? "" : "Not the same";
    };
    for (const field of [first, again, username]) field.addEventListener("input", check);
    check();
  }
}
