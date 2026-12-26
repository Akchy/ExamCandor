"use strict";
// The one-time code: 8 letters and numbers in capitals, with the hyphen put in by itself. For typing, pasting and deleting.
{
  const field = document.querySelector("[name=code]"), hint = document.getElementById("codehint");
  const plain = text => text.toUpperCase().replace(/[^A-HJ-NP-Z2-9]/g, "");
  field.addEventListener("input", e => {
    const typed = field.value, deleting = e.inputType?.startsWith("delete");
    const before = plain(typed.slice(0, field.selectionStart)).length, code = plain(typed).slice(0, 8);
    const hyphen = code.length > 4 || code.length === 4 && !deleting;   // else the hyphen could not be deleted
    field.value = code.slice(0, 4) + (hyphen ? "-" : "") + code.slice(4);
    const at = Math.min(before + (before > 4 || before === 4 && hyphen && !deleting ? 1 : 0), field.value.length);
    field.setSelectionRange(at, at);
    hint.textContent = /[01OI]/i.test(typed) ? "Codes never have 0, O, 1 or I. Look again: it is another character." : "";
  });
}
