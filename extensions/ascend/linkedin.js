// The popup's LinkedIn tab (#167): the two switches, how many were logged today, what's waiting, and the last few.
(() => {
const ASCEND = "http://127.0.0.1:8000";
const $ = (id) => document.getElementById(id);
const get = (defaults) => new Promise((resolve) => chrome.storage.local.get(defaults, resolve));
const set = (values) => new Promise((resolve) => chrome.storage.local.set(values, resolve));
const SAID = { logged: "Logged", added: "Added", already: "Already logged", possible: "Check", ignored: "Not a lead", invalid: "Not logged" };

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function ascendUp() {
  try { return (await fetch(ASCEND + "/leadpursuit/clip/ping", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })).ok; }
  catch { return false; }
}

async function draw() {
  const { live, addNew, queue, counts, log } = await get({ live: false, addNew: false, queue: [], counts: {}, log: [] });
  $("live").checked = live;
  $("add-new").checked = addNew;
  $("add-new").disabled = !live;
  const day = new Date().toLocaleDateString("en-CA");
  const parts = [live ? `${counts[day] || 0} logged today.` : "Off: nothing is tracked."];
  if (queue.length) parts.push(`${queue.length} waiting for Ascend to be running.`);
  $("status").textContent = parts.join(" ");
  $("log").replaceChildren(...log.slice(0, 5).map((row) => el("li", {},
    el("b", { textContent: `${SAID[row.status] || row.status}: ` }),
    row.lead ? el("a", { href: "#", textContent: row.lead.name, onclick: (e) => { e.preventDefault(); chrome.tabs.create({ url: ASCEND + row.lead.url }); } }) : el("span", { textContent: row.name || "someone" }),
    el("span", { className: "small", textContent: row.message ? ` · ${row.message}` : "" }))));
  if (live && !(await ascendUp())) $("status").textContent += " Ascend isn't running on this Mac; requests are kept until it is.";
}

$("live").addEventListener("change", async (e) => { await set({ live: e.target.checked }); draw(); });
$("add-new").addEventListener("change", async (e) => { await set({ addNew: e.target.checked }); draw(); });
chrome.storage.onChanged.addListener(() => { if (!$("tab-linkedin").hidden) draw(); });

window.linkedin = { draw };
})();
