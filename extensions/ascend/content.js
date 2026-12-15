// Ascend's LeadPursuit extension (#167), on linkedin.com. It watches your own clicks and nothing else:
// when you send a connection request, it reads who it went to (name, headline, company, profile link)
// and hands that to background.js, which logs it in LeadPursuit. It clicks nothing, sends nothing to
// LinkedIn, and never reads the note you write (no form field is ever read). With Live tracking off
// in the popup it does nothing at all.
//
// LinkedIn changes its pages often: everything that depends on its markup is in LI below.
(() => {
  const LI = {
    dialog: '[role="dialog"], [role="alertdialog"], .artdeco-modal',
    // A card that holds one person: search results, My Network, "People also viewed".
    card: 'li, [data-chameleon-result-urn], [data-view-name*="search-entity"], .entity-result, .discover-entity-type-card, .artdeco-card, section',
    profileLink: 'a[href*="/in/"]',
    connectLabel: /^invite (.+?) to connect$/i,          // the Connect button's aria-label
    connectText: /^connect$/i,
    inviteLink: /\/preload\/custom-invite\/|custom-invite/i, // Connect as a link (vanityName=<id>)
    sendLabels: [/^send$/i, /^send now$/i, /^send without a note$/i, /^send invitation$/i, /^send without note$/i],
    inviteDialogText: /invit|connect/i,
    pendingLabel: /^pending,? click to withdraw invitation sent to (.+)$/i,
    profileName: "main h1, h1",
    profileHeadline: "main .text-body-medium, .pv-text-details__left-panel .text-body-medium",
    currentCompany: /^current company:\s*(.+?)\.?\s*(click|$)/i, // aria-label on the top card's company button
    notHeadline: /^(•\s*)?(1st|2nd|3rd\+?|connect|message|follow|following|pending|more|view .*profile|.*mutual connection.*|.*followers?|status is .*)$/i,
  };
  const WAIT_MS = 120000;     // a Connect click and its Send belong together for this long
  const PENDING_MS = 8000;    // after a Connect with no dialog, how long to look for "Pending"

  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const label = (el) => clean(el.getAttribute("aria-label") || el.innerText || el.textContent);

  function profileUrl(href) {
    try {
      const url = new URL(href, location.href);
      const m = url.pathname.match(/^\/in\/([^/]+)/i);
      if (m) return `https://www.linkedin.com/in/${m[1]}`;
      const vanity = url.searchParams.get("vanityName");
      return vanity ? `https://www.linkedin.com/in/${vanity}` : "";
    } catch { return ""; }
  }

  function headlineFrom(lines, name) {
    return lines.find((line) => line !== name && !line.startsWith(name) && line.length > 2 && !LI.notHeadline.test(line)) || "";
  }

  function onProfilePage() {
    return /^\/in\/[^/]+/i.test(location.pathname);
  }

  function personFromPage() {
    const companyButton = [...document.querySelectorAll("[aria-label]")].find((el) => LI.currentCompany.test(el.getAttribute("aria-label")));
    return {
      profile_url: profileUrl(location.href),
      name: clean((document.querySelector(LI.profileName) || {}).innerText),
      headline: clean((document.querySelector(LI.profileHeadline) || {}).innerText),
      company: companyButton ? clean(companyButton.getAttribute("aria-label").match(LI.currentCompany)[1]) : "",
    };
  }

  // Whose Connect this is: the card around it, else (on a profile) the profile itself.
  function personFor(control) {
    const fromLabel = (label(control).match(LI.connectLabel) || [])[1] || "";
    const href = control.getAttribute("href") || "";
    if (LI.inviteLink.test(href) && onProfilePage()) {
      const page = personFromPage();
      return { ...page, profile_url: profileUrl(href) || page.profile_url, name: page.name || clean(fromLabel) };
    }
    for (let card = control.closest(LI.card); card; card = card.parentElement && card.parentElement.closest(LI.card)) {
      const link = card.querySelector(LI.profileLink);
      if (!link) continue;
      const url = profileUrl(link.href);
      if (onProfilePage() && url === profileUrl(location.href)) break;          // the profile's own top card
      const lines = String(card.innerText || "").split("\n").map(clean).filter(Boolean);
      const name = clean(fromLabel) || clean(link.innerText).split(" View")[0] || lines[0] || "";
      return { profile_url: url, name, headline: headlineFrom(lines, name), company: "" };
    }
    if (onProfilePage()) {
      const page = personFromPage();
      return { ...page, name: page.name || clean(fromLabel) };
    }
    return { profile_url: profileUrl(href), name: clean(fromLabel), headline: "", company: "" };
  }

  let waiting = null;                  // {person, at, sent}
  const reported = new Set();          // profile links already reported on this page

  function report(person) {
    if (!person || !person.profile_url || reported.has(person.profile_url)) return;
    reported.add(person.profile_url);
    chrome.runtime.sendMessage({ type: "connection-sent", person, sent_at: new Date().toISOString() });
  }

  function live(then) {
    chrome.storage.local.get({ live: false }, (s) => { if (s.live) then(); });
  }

  function dialogOpen() {
    return [...document.querySelectorAll(LI.dialog)].some((d) => LI.inviteDialogText.test(d.innerText || ""));
  }

  // Some Connect buttons send at once, with no dialog: the button turns to "Pending".
  function watchForPending(entry) {
    const started = Date.now();
    const timer = setInterval(() => {
      if (entry.sent || waiting !== entry || Date.now() - started > PENDING_MS) { clearInterval(timer); return; }
      if (dialogOpen()) return;                                   // the dialog's Send decides
      const pending = [...document.querySelectorAll("[aria-label]")].some((el) => {
        const m = el.getAttribute("aria-label").match(LI.pendingLabel);
        return m && (!entry.person.name || clean(m[1]).toLowerCase() === entry.person.name.toLowerCase());
      });
      if (pending) { entry.sent = true; clearInterval(timer); report(entry.person); }
    }, 400);
  }

  function isConnect(control) {
    const text = label(control);
    return LI.connectLabel.test(text) || LI.connectText.test(text) || LI.inviteLink.test(control.getAttribute("href") || "");
  }

  function isSend(control) {
    const text = label(control);
    return LI.sendLabels.some((re) => re.test(text));
  }

  document.addEventListener("click", (event) => {
    const control = event.target instanceof Element && event.target.closest("button, a, [role=button]");
    if (!control) return;
    if (isConnect(control)) {
      live(() => {
        waiting = { person: personFor(control), at: Date.now(), sent: false };
        watchForPending(waiting);
      });
      return;
    }
    const dialog = control.closest(LI.dialog);
    if (dialog && isSend(control) && LI.inviteDialogText.test(dialog.innerText || "")) {
      live(() => {
        const entry = waiting && Date.now() - waiting.at < WAIT_MS ? waiting : null;
        const person = entry ? entry.person : onProfilePage() ? personFromPage() : null;
        if (entry) entry.sent = true;
        waiting = null;
        report(person);
      });
    }
  }, true);

  // Another page in LinkedIn's single-page app: a fresh start.
  let path = location.pathname;
  setInterval(() => { if (location.pathname !== path) { path = location.pathname; reported.clear(); waiting = null; } }, 1000);
})();
