"use strict";
// The log follows the filters while they are changed, and loads older entries when its end comes near. Without this script, the buttons do it.
{
  const $ = id => document.getElementById(id), form = $("filters");
  let asked = 0, timer, older = "", busy = false;   // older: the address of the next part, or ""
  $("show").hidden = true;
  const get = async at => {   // the #log of that page, or null
    const res = await fetch(at, { headers: { Accept: "text/html" } }).catch(() => null), text = await res?.text().catch(() => "");
    return res?.ok && new DOMParser().parseFromString(text, "text/html").getElementById("log") || null;
  };

  const watch = new IntersectionObserver(seen => { if (seen.at(-1).isIntersecting) more(); });
  const ready = () => {   // after every part: wait for the end to come near
    watch.disconnect();
    older = $("older")?.getAttribute("href") || "";
    if (older) { $("end").innerHTML = "<i></i>Loading older entries…"; watch.observe($("end").firstChild); }
    const n = $("entries").querySelectorAll(".entry").length;
    if (!new URLSearchParams(location.search).get("before"))
      $("count").textContent = older ? `The newest ${n.toLocaleString("en")} entries ${$("count").dataset.in}. Scroll down for older ones.` : `${n.toLocaleString("en")} ${n === 1 ? "entry" : "entries"} ${$("count").dataset.in}`;
  };
  const more = async () => {
    if (busy || !older) return;
    const mine = asked; busy = true;
    const part = await get(older);
    if (mine !== asked) return;   // the filters changed meanwhile
    busy = false;
    if (!part) {
      watch.disconnect();
      $("end").innerHTML = 'The older entries could not be loaded. <button type="button">Try again</button>';
      $("end").querySelector("button").onclick = () => { $("end").textContent = "Loading older entries…"; more(); };
      return;
    }
    const its = part.querySelector("#entries"), first = its.querySelector(".logday");
    if (first?.dataset.day === [...$("entries").querySelectorAll(".logday")].at(-1)?.dataset.day) first?.remove();   // the same day goes on
    $("end").replaceWith(...[...its.children].map(x => document.adoptNode(x)));
    ready();
  };

  const place = () => { $("newest").hidden = $("entries").scrollTop < 400 && scrollY < 600; };
  document.addEventListener("scroll", place, { capture: true, passive: true });   // the box or the page
  document.addEventListener("click", e => {
    if (e.target.id !== "newest") return;
    $("entries").scrollTop = 0; scrollTo(0, 0); $("entries").focus({ preventScroll: true });
  });

  const show = async () => {
    const mine = ++asked, at = `/log?${new URLSearchParams(new FormData(form))}`;
    busy = false; watch.disconnect();
    const list = await get(at);
    if (mine !== asked) return;   // more was typed meanwhile
    if (!list) { location.href = at; return; }
    $("log").replaceWith(document.adoptNode(list));
    history.replaceState(null, "", at);
    ready(); place();
  };
  form.addEventListener("input", e => { if (e.target.id === "period") for (const x of form.querySelectorAll(".own")) x.hidden = e.target.value !== "dates"; clearTimeout(timer); timer = setTimeout(show, e.target.name === "q" ? 250 : 0); });
  form.addEventListener("submit", e => { e.preventDefault(); clearTimeout(timer); show(); });
  ready();
}
