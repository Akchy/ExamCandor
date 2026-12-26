"use strict";
// Runs before the page is drawn, so that it does not flash the other theme or menu.
{
  const root = document.documentElement, review = location.pathname.endsWith("/review");
  const get = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const theme = get("theme");
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  root.dataset.page = review ? "review" : "other";
  // The menu starts closed on the review screen, to leave room for the video, and on a phone.
  root.dataset.menu = innerWidth < 800 ? "closed" : get(review ? "menu-review" : "menu") || (review ? "closed" : "open");
  if (review && Number(get("size"))) root.style.setProperty("--shown", `${Number(get("size"))}px`);
  if (review && Number(get("list-width"))) root.style.setProperty("--list", `${Number(get("list-width"))}px`);
  root.dataset.list = innerWidth < 800 ? "closed" : get("list") || (innerWidth < 1200 ? "closed" : "open");
}
