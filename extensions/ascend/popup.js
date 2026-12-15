// The popup's two tabs: DreamList (save the posting you're on) and LinkedIn (connection tracking, #167).
// It opens on LinkedIn's tab on linkedin.com, where DreamList reads nothing, and on DreamList's elsewhere.
// DreamList reads the page only when its tab is first shown.
const TABS = { dreamlist: () => window.dreamlist.start(), linkedin: () => window.linkedin.draw() };
const opened = new Set();

function select(name, focus = false) {
  for (const key of Object.keys(TABS)) {
    const on = key === name, button = document.getElementById(`tab-btn-${key}`);
    button.setAttribute("aria-selected", String(on));
    button.tabIndex = on ? 0 : -1;
    document.getElementById(`tab-${key}`).hidden = !on;
    if (on && focus) button.focus();
  }
  if (name === "linkedin" || !opened.has(name)) TABS[name]();       // LinkedIn's counts are redrawn every time
  opened.add(name);
}

for (const key of Object.keys(TABS)) {
  const button = document.getElementById(`tab-btn-${key}`);
  button.addEventListener("click", () => select(key));
  button.addEventListener("keydown", (e) => {                       // arrow keys move between tabs
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const keys = Object.keys(TABS), next = keys[(keys.indexOf(key) + (e.key === "ArrowRight" ? 1 : keys.length - 1)) % keys.length];
    select(next, true);
  });
}

chrome.tabs.query({ active: true, currentWindow: true }, ([tab]) => {
  let host = "";
  try { host = new URL((tab && tab.url) || "").hostname; } catch { /* chrome:// and the like */ }
  select(/(^|\.)linkedin\.com$/.test(host) ? "linkedin" : "dreamlist");
});
