// The popup's DreamList tab (build plan Red 1c, #39). When the tab opens it collects the
// page you're on and sends it to Ascend on this Mac, which reads it
// (apps/dreamlist/page_reader.py) and fills in the form; Save sends the form
// (clip.py). Only unsaved edits are kept here, until you save them.
(() => {
const ASCEND = "http://127.0.0.1:8000";
const view = document.getElementById("view");

// Runs inside the page, only when you click. Form fields and scripts are left out.
function collect() {
  const meta = (name) => (document.querySelector(`meta[property="${name}"], meta[name="${name}"]`) || {}).content || "";
  const main = document.querySelector("main") || document.querySelector("[role=main]") || document.querySelector("article") || document.body;
  const copy = document.documentElement.cloneNode(true);
  // Frames stay: an embedded job board's address says whose it is.
  copy.querySelectorAll("script:not([src*='greenhouse.io']), style, noscript, template, svg, img, picture, video, canvas, input, textarea, select, link").forEach((e) => e.remove());
  const headings = [...document.querySelectorAll("h1, h2, h3")].map((h) => h.innerText.trim()).filter(Boolean).slice(0, 40);
  return {
    url: location.href, title: document.title, og_title: meta("og:title"), site_name: meta("og:site_name"), headings,
    ld: [...document.querySelectorAll('script[type="application/ld+json"]')].map((s) => s.textContent).filter((t) => t.includes("JobPosting")).slice(0, 20),
    selected: String(getSelection() || ""), main_text: main.innerText.slice(0, 200000), html: copy.outerHTML.slice(0, 3000000),
  };
}

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
const button = (text, onclick, className = "") => el("button", { type: "button", textContent: text, onclick, className });
const show = (...nodes) => view.replaceChildren(...nodes.filter(Boolean));

async function ask(path, body) {
  const resp = await fetch(ASCEND + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => { throw new Error("Ascend isn't running on this Mac."); });
  const data = await resp.json().catch(() => null);
  if (!data) throw new Error(resp.status === 404 ? "This Ascend doesn't have the extension's side yet. Pull and restart it." : `Ascend answered ${resp.status}.`);
  if (!resp.ok) throw new Error(data.message || `Ascend answered ${resp.status}.`);
  return data;
}

function failed(error) {
  show(el("h1", { textContent: "Couldn't read this page" }), el("p", { className: "error", textContent: error.message }), el("div", { className: "row" }, button("Try again", start, "primary")));
}

function openCard(card, primary = true) {
  return button("Open card", () => { chrome.tabs.create({ url: ASCEND + card.url }); window.close(); }, primary ? "primary" : "");
}

// Chrome closes the popup when you click outside it, so edits that aren't saved yet
// are kept here, for this posting only, until you save, start over, or open it on another.
const draft = {
  read(key) { try { const d = JSON.parse(localStorage.getItem("draft")); return d && d.key === key && Date.now() - d.at < 36e5 ? d.edits : {}; } catch { return {}; } },
  write(key, edits) { try { localStorage.setItem("draft", JSON.stringify({ key, edits, at: Date.now() })); } catch { /* too long to keep */ } },
  clear() { localStorage.removeItem("draft"); },
};

// What Ascend read, to check and change. Nothing is saved until Save.
function form(data, pageUrl) {
  const { opening, card } = data;
  const key = [pageUrl, opening.title || "", card ? card.id : ""].join(" ");
  const edits = draft.read(key);
  if (data.source === "what you selected") delete edits.description;      // selecting text again is the newer choice
  const restored = Object.keys(edits).length > 0;
  const inputs = {};
  const field = (name, text, tag = "input", type = "text") => {
    const input = el(tag, { name, value: edits[name] ?? opening[name] ?? "", autocomplete: "off", spellcheck: false });
    if (tag === "input") input.type = type;
    inputs[name] = input;
    return el("label", { textContent: text }, input);
  };
  const error = el("p", { className: "error small", hidden: true, role: "alert" });
  const save = el("button", { type: "submit", className: "primary", textContent: card ? "Save changes" : "Save to DreamList" });
  const from = { page: "from the page" }[data.source] || (data.source ? (data.source.endsWith("feed") ? `from the ${data.source}` : data.source) : "");
  const description = field("description", "", "textarea");
  const label = document.createTextNode("");
  description.prepend(label);
  const count = () => { label.data = inputs.description.value ? `Job description: ${inputs.description.value.length.toLocaleString()} characters${from && !("description" in edits) ? `, ${from}` : ""}` : "Job description: none found. Paste it, or select it on the page and open this again."; };

  const node = el("form", {
    oninput: (e) => { edits[e.target.name] = e.target.value; draft.write(key, edits); count(); },
    onsubmit: async (e) => {
      e.preventDefault();
      save.disabled = true;
      error.hidden = true;
      try {
        const body = Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.value]));
        const reply = await ask("/dreamlist/clip/save", { ...body, card: card ? card.id : null });
        draft.clear();
        saved(reply);
      } catch (err) { error.textContent = err.message; error.hidden = false; save.disabled = false; }
    },
  },
    field("company", "Company"), field("title", "Role"),
    el("div", { className: "pair" }, field("location", "Location"), field("posted_at", "Date posted", "input", "date")),
    field("url", "Link"), description,
    el("div", { className: "actions" }, error, el("div", { className: "row" }, save,
      card ? openCard(card, false) : null,
      restored ? button("Start over", () => { draft.clear(); form(data, pageUrl); }) : null)));
  count();

  const notes = [
    card ? `Already in Applications, under ${card.stage}.` : "Not saved yet.",
    data.waiting ? "It's waiting in Discover; saving keeps it." : "",
    restored ? "Your unsaved edits are back." : "",
  ];
  show(el("p", { className: "small", textContent: notes.filter(Boolean).join(" ") }),
    data.why.length ? el("div", { className: "warn", textContent: data.why.join(" ") }) : null, node);
}

function saved(data) {
  const { card } = data;
  const error = el("p", { className: "error small", hidden: true });
  const say = (e) => { error.textContent = e.message; error.hidden = false; };
  const names = { company: "company", title: "role", url: "link", location: "location", description: "job description", posted_at: "date posted" };
  const list = data.filled.map((n) => names[n]).join(", ");
  const what = { saved: "Saved under To apply", changed: list ? "Changes saved" : "Nothing to change", already: `Already in Applications, under ${card.stage}` }[data.status];
  const note = data.status === "changed" ? (list ? `Changed its ${list}.` : "") : data.status === "already" ? `${list ? `Added its ${list}. ` : ""}Its other details weren't changed.` : "";

  let target = null;
  if (data.off_target) {
    target = el("div", { className: "warn" }, el("div", { textContent: `${card.company} isn't on your target list, so AutoApply may apply there too.` }),
      el("div", { className: "row" }, button("Add to target companies", async (e) => {
        e.target.disabled = true;
        try { await ask("/dreamlist/clip/target", { card: card.id }); target.replaceChildren(`${card.company} is on your target list. AutoApply will skip it.`); }
        catch (err) { e.target.disabled = false; say(err); }
      })));
  }
  const undo = data.undo && button("Undo", async () => {
    try { await ask("/dreamlist/clip/undo", { undo: data.undo }); show(el("h1", { textContent: "Removed" }), el("p", { textContent: `${card.title} at ${card.company} is out of Applications.` })); }
    catch (err) { say(err); }
  });

  show(
    el("p", { className: "small", textContent: what }), el("h1", { textContent: card.title }), el("p", { textContent: card.company }),
    note ? el("p", { className: "small", textContent: note }) : null,
    el("p", { className: "small", textContent: card.description ? `Job description: ${card.description.toLocaleString()} characters` : "No job description." }),
    target, error, el("div", { className: "row" }, openCard(card), undo));
}

async function start() {
  show(el("p", { className: "busy", textContent: "Reading the posting…" }));
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const url = tab.url || "";
    let page = { url };
    const host = /^https?:/.test(url) ? new URL(url).hostname : "";
    // Nothing is read on LinkedIn: it bans extensions that copy its pages.
    if (host && !/(^|\.)linkedin\.com$/.test(host)) {
      try { page = (await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: collect }))[0].result || page; }
      catch { page = { url }; }      // a PDF, the Chrome Web Store: the form, with the link
    }
    form(await ask("/dreamlist/clip/read", page), page.url);
  } catch (err) { failed(err); }
}

window.dreamlist = { start };
})();
