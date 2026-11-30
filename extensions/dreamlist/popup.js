// Ascend's Chrome extension (build plan Red 1c, #39). On a click it collects the
// page you're on and sends it to Ascend on this Mac, which decides what it is
// and saves it (apps/dreamlist/page_reader.py, clip.py). Nothing is kept here.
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
  show(el("h1", { textContent: "Not saved" }), el("p", { className: "error", textContent: error.message }), el("div", { className: "row" }, button("Try again", start, "primary")));
}

const openCard = (card, primary = true) => button("Open card", () => { chrome.tabs.create({ url: ASCEND + card.url }); window.close(); }, primary ? "primary" : "");

function saved(data) {
  const { card, description } = data;
  const isNew = data.status === "saved";
  const error = el("p", { className: "error small", hidden: true });
  const say = (e) => { error.textContent = e.message; error.hidden = false; };
  const names = { location: "location", description: "job description", posted_at: "date posted" };
  const filled = (data.filled || []).map((n) => names[n]);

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
    el("p", { className: "small", textContent: isNew ? "Saved under To apply" : `Already in Applications, under ${card.stage}` }),
    el("h1", { textContent: card.title }), el("p", { textContent: card.company }),
    filled.length ? el("p", { className: "small", textContent: `Added its ${filled.join(", ")}.` }) : null,
    description.length
      ? el("div", {}, el("p", { className: "small", textContent: `Job description: ${description.length.toLocaleString()} characters${description.source ? `, from ${description.source === "page" ? "the page" : description.source.endsWith("feed") ? `the ${description.source}` : description.source}` : ""}` }), el("p", { className: "quote", textContent: `${description.start}…` }))
      : pasteBox(data, say),
    target, error, el("div", { className: "row" }, openCard(card), undo));
}

function pasteBox(data, say) {
  const text = el("textarea", { placeholder: "Paste the job description, for Tailor resume" });
  return el("div", {}, el("div", { className: "warn", textContent: "No job description found. Select it on the page and click the button again, or paste it." }), text,
    el("div", { className: "row" }, button("Save description", async () => {
      if (!text.value.trim()) return;
      try { saved({ ...(await ask("/dreamlist/clip", { typed: true, url: data.sent_url, company: data.card.company, title: data.card.title, description: text.value })), undo: data.undo, status: data.status, sent_url: data.sent_url }); }
      catch (err) { say(err); }
    })));
}

function form(data, why) {
  const o = data.opening;
  const field = (name, text, value, tag = "input") => el("label", { textContent: text }, el(tag, { name, value: value || "", autocomplete: "off" }));
  const error = el("p", { className: "error small", hidden: true });
  const node = el("form", { onsubmit: async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(node));
    try {
      const reply = await ask("/dreamlist/clip", { typed: true, ...body });
      if (reply.status === "form") { error.textContent = reply.why.join(" "); error.hidden = false; } else saved({ ...reply, sent_url: body.url });
    } catch (err) { error.textContent = err.message; error.hidden = false; }
  } },
    field("company", "Company", o.company), field("title", "Role", o.title), field("location", "Location (optional)", o.location),
    field("url", "Link", o.url), field("description", "Job description (optional)", o.description, "textarea"),
    error, el("div", { className: "row" }, el("button", { type: "submit", className: "primary", textContent: "Save" })));
  show(el("h1", { textContent: "Add an opening" }), el("p", { className: "small", textContent: why.join(" ") }), node);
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
    const reply = await ask("/dreamlist/clip", page);
    if (reply.status === "form") form(reply, reply.why); else saved({ ...reply, sent_url: page.url });
  } catch (err) { failed(err); }
}

start();
