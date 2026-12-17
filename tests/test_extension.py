"""The Ascend extension's LinkedIn side (#167): what it asks for, what its content script reports, and the popup's tabs.

The content script runs in real Chrome (Playwright) on small stand-ins for LinkedIn's pages, with
the extension's `chrome` API stubbed; skipped where there's no Chrome (CI).
"""
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXT = ROOT / "extensions/ascend"
CONTENT = (EXT / "content.js").read_text()


def test_one_extension_with_both_sides():
    assert [p.name for p in (ROOT / "extensions").iterdir() if p.is_dir()] == ["ascend"]
    manifest = json.loads((EXT / "manifest.json").read_text())
    assert manifest["manifest_version"] == 3 and manifest["name"] == "Ascend" and manifest["background"] == {"service_worker": "background.js"}
    assert set(manifest["permissions"]) == {"activeTab", "scripting", "storage", "alarms"} and manifest["host_permissions"] == ["http://127.0.0.1/*"]
    assert manifest["content_scripts"] == [{"matches": ["https://www.linkedin.com/*"], "js": ["content.js"], "run_at": "document_idle"}]
    for icon in manifest["icons"].values():
        assert (EXT / icon).exists()


def test_it_never_reads_the_note_or_writes_markup():
    for name in ("content.js", "background.js", "linkedin.js", "popup.js"):
        code = (EXT / name).read_text()
        assert "innerHTML" not in code and "outerHTML" not in code, name
    assert "textarea" not in CONTENT and ".value" not in CONTENT and "input" not in CONTENT.replace("inviteDialogText", "")
    background = (EXT / "background.js").read_text()
    assert "if (!live) return;" in background and '"/leadpursuit/clip/connection"' in background


def test_the_dreamlist_tab_still_reads_nothing_on_linkedin():
    dreamlist = (EXT / "dreamlist.js").read_text()
    assert dreamlist.index("linkedin") < dreamlist.index("executeScript({") and "/leadpursuit/" not in dreamlist


PROFILE = """<!doctype html><html><body><main>
<section class="artdeco-card">
  <a href="/in/jane-doe/overlay/photo/">photo</a>
  <h1>Jane Doe</h1>
  <div class="text-body-medium">Software Engineer at Stripe | ex-Meta</div>
  <button aria-label="Current company: Stripe. Click to skip to experience card">Stripe</button>
  <button id="connect" aria-label="Invite Jane Doe to connect">Connect</button>
</section>
<aside><section class="artdeco-card"><h2>People also viewed</h2><ul>
  <li><a href="https://www.linkedin.com/in/john-roe?miniProfileUrn=x">John Roe</a> <span>• 2nd</span>
      <div>Technical Recruiter at Acme</div><button id="connect-john" aria-label="Invite John Roe to connect">Connect</button></li>
</ul></section></aside>
</main>
<script>
  // LinkedIn's invite dialog, as far as the script cares: a note field, Send, Send without a note, Dismiss.
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (/to connect$/.test(b.getAttribute("aria-label") || "")) {
      const d = document.createElement("div"); d.setAttribute("role", "dialog"); d.id = "dialog";
      d.innerHTML = '<h2>Add a note to your invitation?</h2><textarea id="note"></textarea>' +
        '<button id="dismiss" aria-label="Dismiss">x</button><button id="send-plain" aria-label="Send without a note">Send without a note</button>' +
        '<button id="send" aria-label="Send invitation">Send</button>';
      document.body.append(d);
    }
    if (b.id === "dismiss" || /^send/i.test(b.getAttribute("aria-label") || "")) setTimeout(() => document.getElementById("dialog").remove(), 0);
  });
</script></body></html>"""

SEARCH = """<!doctype html><html><body><main><ul>
<li class="reusable-search__result-container"><div>
  <a href="https://www.linkedin.com/in/ana-lee-123/"><span>Ana Lee</span></a> <span>• 3rd+</span>
  <div>Engineering Manager @ Globex</div><div>New York, NY</div>
  <button id="connect-ana" aria-label="Invite Ana Lee to connect">Connect</button>
</div></li>
</ul></main>
<script>
  // This one sends at once: the button turns to Pending, with no dialog.
  document.getElementById("connect-ana").addEventListener("click", (e) => setTimeout(() => {
    e.target.setAttribute("aria-label", "Pending, click to withdraw invitation sent to Ana Lee"); e.target.textContent = "Pending";
  }, 300));
</script></body></html>"""

SHADOW_PROFILE = """<!doctype html><html><body><main>
<section class="artdeco-card">
  <h1>Bam Lee</h1>
  <div class="text-body-medium">Founder at Mesh</div>
  <button id="connect" aria-label="Invite Bam Lee to connect">Connect</button>
</section>
<aside><ul><li><a href="/in/old-friend/">Old Friend</a>
  <button aria-label="Pending, click to withdraw invitation sent to Old Friend">Pending</button></li></ul></aside>
</main><div id="interop-outlet"></div>
<script>
  // LinkedIn's invite dialog as it is now (#169): inside a shadow root, so a click on Send reaches the
  // document as a click on #interop-outlet. ?send= sets its Send button's label.
  const params = new URLSearchParams(location.search);
  const sendLabel = params.get("send") || "Send invitation";
  const shadow = document.getElementById("interop-outlet").attachShadow({ mode: "open" });
  const connect = document.getElementById("connect");
  connect.addEventListener("click", () => {
    const d = document.createElement("div"); d.setAttribute("role", "dialog"); d.id = "dialog";
    d.innerHTML = '<h2>Add a note to your invitation?</h2><textarea id="note"></textarea>' +
      '<button id="dismiss" aria-label="Dismiss">x</button><button id="send">Send</button>';
    d.querySelector("#send").setAttribute("aria-label", sendLabel);
    d.querySelector("#dismiss").addEventListener("click", () => d.remove());
    d.querySelector("#send").addEventListener("click", () => setTimeout(() => {
      d.remove();
      if (params.get("pending") === "no") return;                    // ?pending=no: only the Send click can tell
      connect.setAttribute("aria-label", "Pending, click to withdraw invitation sent to Bam Lee"); connect.textContent = "Pending";
    }, 200));
    shadow.append(d);
  });
</script></body></html>"""

BAM = {"profile_url": "https://www.linkedin.com/in/bam-lee-1", "name": "Bam Lee", "headline": "Founder at Mesh", "company": ""}


MENU_PROFILE = """<!doctype html><html><body><main>
<section class="artdeco-card">
  <h1>Pat Kim</h1>
  <div class="text-body-medium">Founder at Parallel</div>
  <button aria-label="Current company: Parallel. Click to skip to experience card">Parallel</button>
  <a href="/messaging/compose/">Message</a>
  <button id="more" aria-label="More">More</button>
  <span id="state"></span>
  <div role="menu" id="menu" hidden>
    <div role="menuitem" id="menu-pdf">Save to PDF</div>
    <div role="menuitem" id="menu-connect" aria-label="Invite Pat Kim to connect"><span>Connect</span></div>
  </div>
</section>
</main>
<script>
  // A creator profile (#172): no Connect button, Connect is a menu item under More, and it sends at once.
  // ?pending=already: the request was sent before the page opened.
  const pending = () => { const b = document.createElement("button");
    b.setAttribute("aria-label", "Pending, click to withdraw invitation sent to Pat Kim"); b.textContent = "Pending";
    document.getElementById("state").append(b); };
  if (new URLSearchParams(location.search).get("pending") === "already") pending();
  document.getElementById("more").addEventListener("click", () => { document.getElementById("menu").hidden = false; });
  document.getElementById("menu-connect").addEventListener("click", () => {
    document.getElementById("menu").hidden = true; setTimeout(pending, 300);
  });
  window.sendSomehow = () => setTimeout(pending, 100);      // a request sent in a way the script can't see
</script></body></html>"""

PAT = {"profile_url": "https://www.linkedin.com/in/pat-kim", "name": "Pat Kim", "headline": "Founder at Parallel", "company": "Parallel"}


STUB = """window.__sent = []; window.__live = %s;
window.chrome = { runtime: { sendMessage: (m) => window.__sent.push(m) },
                  storage: { local: { get: (d, cb) => cb(Object.assign({}, d, { live: window.__live })) } } };"""


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
    except Exception as exc:                                   # pragma: no cover
        pytest.skip(f"no Playwright: {exc}")
    try:
        b = pw.chromium.launch(headless=True, channel="chrome")
    except Exception as exc:
        pw.stop()
        pytest.skip(f"no Chrome for Playwright: {exc}")
    yield b
    b.close()
    pw.stop()


def open_page(browser, url, html, live=True):
    page = browser.new_page()
    page.route("https://www.linkedin.com/**", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
    page.add_init_script(STUB % ("true" if live else "false"))
    page.goto(url)
    page.add_script_tag(content=CONTENT)
    return page


def sent(page):
    return page.evaluate("window.__sent")


def wait_sent(page, n=1):
    page.wait_for_function(f"window.__sent.length >= {n}", timeout=5000)
    return sent(page)


def test_sending_from_a_profile_reports_who_and_never_the_note(browser):
    page = open_page(browser, "https://www.linkedin.com/in/jane-doe/", PROFILE)
    page.click("#connect")
    page.fill("#note", "Hi Jane, loved your talk!")
    page.click("#send")
    [msg] = wait_sent(page)
    assert msg["type"] == "connection-sent" and msg["sent_at"]
    assert msg["person"] == {"profile_url": "https://www.linkedin.com/in/jane-doe", "name": "Jane Doe",
                             "headline": "Software Engineer at Stripe | ex-Meta", "company": "Stripe"}
    assert "loved your talk" not in json.dumps(msg)
    page.close()


def test_a_card_on_a_profile_page_is_that_card_s_person(browser):
    page = open_page(browser, "https://www.linkedin.com/in/jane-doe/", PROFILE)
    page.click("#connect-john")
    page.click("#send-plain")
    [msg] = wait_sent(page)
    assert msg["person"] == {"profile_url": "https://www.linkedin.com/in/john-roe", "name": "John Roe",
                             "headline": "Technical Recruiter at Acme", "company": ""}
    page.close()


def test_a_cancelled_invite_reports_nothing(browser):
    page = open_page(browser, "https://www.linkedin.com/in/jane-doe/", PROFILE)
    page.click("#connect")
    page.click("#dismiss")
    page.wait_for_timeout(1500)
    assert sent(page) == []
    page.close()


def test_a_connect_that_sends_at_once_is_reported_when_it_turns_pending(browser):
    page = open_page(browser, "https://www.linkedin.com/search/results/people/?keywords=ana", SEARCH)
    page.click("#connect-ana")
    [msg] = wait_sent(page)
    assert msg["person"] == {"profile_url": "https://www.linkedin.com/in/ana-lee-123", "name": "Ana Lee",
                             "headline": "Engineering Manager @ Globex", "company": ""}
    page.close()


def test_the_same_person_twice_on_a_page_is_reported_once(browser):
    page = open_page(browser, "https://www.linkedin.com/in/jane-doe/", PROFILE)
    for _ in range(2):
        page.click("#connect")
        page.click("#send-plain")
    page.wait_for_timeout(800)
    assert len(sent(page)) == 1
    page.close()


def test_with_live_tracking_off_nothing_is_reported(browser):
    for url, html, clicks in (("https://www.linkedin.com/in/jane-doe/", PROFILE, ("#connect", "#send")),
                              ("https://www.linkedin.com/search/results/people/?keywords=ana", SEARCH, ("#connect-ana",))):
        page = open_page(browser, url, html, live=False)
        for selector in clicks:
            page.click(selector)
        page.wait_for_timeout(1500)
        assert sent(page) == []
        page.close()


BACKGROUND_HARNESS = r"""
const vm = require("vm"), fs = require("fs");
const store = {}; let listener, alarm, up = false; const posts = [];
const chrome = {
  storage: { local: { get: (d, cb) => cb(Object.assign({}, d, JSON.parse(JSON.stringify(store)))), set: (v, cb) => { Object.assign(store, JSON.parse(JSON.stringify(v))); cb && cb(); } } },
  runtime: { onMessage: { addListener: (f) => listener = f }, onInstalled: { addListener: () => {} }, onStartup: { addListener: () => {} } },
  alarms: { create: () => {}, onAlarm: { addListener: (f) => alarm = f } },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
};
async function fetch(url, opts) {
  if (!up) throw new TypeError("Failed to fetch");
  const body = JSON.parse(opts.body); posts.push({ url, body });
  return { status: 200, json: async () => ({ status: body.add_new ? "added" : "logged", message: "ok", lead: { id: 1, name: body.name, url: "/leadpursuit/1" } }) };
}
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), { chrome, fetch, console, Date, JSON, Promise, Boolean, String });
const tick = () => new Promise((r) => setTimeout(r, 30));
const tab = { tab: { id: 1 } }, person = { profile_url: "https://www.linkedin.com/in/jane-doe", name: "Jane Doe", headline: "", company: "" };
(async () => {
  const out = {};
  listener({ type: "connection-sent", person, sent_at: "2026-12-15T15:00:00Z" }, tab); await tick();
  out.off = { posts: posts.length, queue: (store.queue || []).length };                         // live off: nothing
  store.live = true;
  listener({ type: "connection-sent", person, sent_at: "2026-12-15T15:00:00Z" }, tab); await tick();
  out.down = { posts: posts.length, queue: store.queue.length };                                 // Ascend off: kept
  listener({ type: "connection-sent", person }, {}); await tick();                               // not from a tab: ignored
  up = true; store.addNew = true; alarm({ name: "retry" }); await tick();
  out.up = { posts: posts.length, queue: store.queue.length, add_new: posts[0].body.add_new, sent_at: posts[0].body.sent_at,
             url: posts[0].url, log: store.log.map((r) => r.status), count: Object.values(store.counts)[0] };
  listener({ type: "connection-sent", person, sent_at: "2026-12-15T16:00:00Z" }, tab); await tick();
  out.later = { add_new: posts[1].body.add_new, log: store.log.map((r) => r.status) };
  console.log(JSON.stringify(out));
})();
"""


def test_the_background_keeps_requests_until_ascend_answers(tmp_path):
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("no Node")
    harness = tmp_path / "harness.js"
    harness.write_text(BACKGROUND_HARNESS)
    out = json.loads(subprocess.run([node, str(harness), str(EXT / "background.js")], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out["off"] == {"posts": 0, "queue": 0}
    assert out["down"] == {"posts": 0, "queue": 1}
    assert out["up"] == {"posts": 1, "queue": 0, "add_new": False, "sent_at": "2026-12-15T15:00:00Z",       # the switch as it was when sent
                         "url": "http://127.0.0.1:8000/leadpursuit/clip/connection", "log": ["logged"], "count": 1}
    assert out["later"] == {"add_new": True, "log": ["added", "logged"]}


POPUP_STUB = """window.__store = {live: false, addNew: false, queue: [{}], counts: {}, log: [
  {status: "added", name: "John Roe", message: "Added John Roe (Acme) under Contacted.", lead: {name: "John Roe", url: "/leadpursuit/7"}},
  {status: "possible", name: "Jane Doe", message: "Not logged: check.", lead: null}]};
window.__fetches = [];
window.chrome = { storage: { local: { get: (d, cb) => cb(Object.assign({}, d, window.__store)), set: (v, cb) => { Object.assign(window.__store, v); cb && cb(); } },
                             onChanged: { addListener: () => {} } },
                  tabs: { create: () => {}, query: (q, cb) => { const tabs = [{ id: 1, url: %s }]; return cb ? cb(tabs) : Promise.resolve(tabs); } },
                  scripting: { executeScript: async () => [{ result: { url: %s } }] } };
window.fetch = async (url) => { window.__fetches.push(url); if (url.endsWith("/ping")) return { ok: true }; throw new TypeError("Failed to fetch"); };"""


def open_popup(browser, tab_url):
    page = browser.new_page()
    html = (EXT / "popup.html").read_text().replace('<link rel="stylesheet" href="popup.css">', "")
    for name in ("dreamlist.js", "linkedin.js", "popup.js"):
        html = html.replace(f'<script src="{name}"></script>', "")
    page.route("https://ext.test/**", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
    page.add_init_script(POPUP_STUB % (json.dumps(tab_url), json.dumps(tab_url)))
    page.goto("https://ext.test/popup.html")
    for name in ("dreamlist.js", "linkedin.js", "popup.js"):
        page.add_script_tag(content=(EXT / name).read_text())
    return page


def test_on_linkedin_the_popup_opens_on_the_linkedin_tab_with_its_two_switches(browser):
    page = open_popup(browser, "https://www.linkedin.com/in/jane-doe/")
    page.wait_for_function("document.getElementById('status').textContent.length > 0")
    assert page.is_visible("#tab-linkedin") and page.is_hidden("#tab-dreamlist")
    assert page.get_attribute("#tab-btn-linkedin", "aria-selected") == "true"
    assert not [u for u in page.evaluate("window.__fetches") if "/dreamlist/" in u]          # DreamList hasn't read anything
    assert page.is_disabled("#add-new") and not page.is_checked("#live")
    assert "Off: nothing is tracked." in page.text_content("#status") and "1 waiting for Ascend" in page.text_content("#status")
    page.check("#live")
    page.wait_for_function("!document.getElementById('add-new').disabled")
    page.check("#add-new")
    assert page.evaluate("[window.__store.live, window.__store.addNew]") == [True, True]
    page.wait_for_function("document.getElementById('status').textContent.includes('logged today')")
    log = page.text_content("#log")
    assert "Added: John Roe" in log and "Check: Jane Doe" in log
    page.click("#tab-btn-dreamlist")                                                         # the other tab, on demand
    page.wait_for_function("window.__fetches.some((u) => u.endsWith('/dreamlist/clip/read'))")
    assert page.is_visible("#tab-dreamlist") and page.is_hidden("#tab-linkedin")
    page.close()


def test_elsewhere_the_popup_opens_on_dreamlist_and_the_tabs_switch(browser):
    page = open_popup(browser, "https://jobs.example/role/1")
    page.wait_for_function("document.getElementById('view').textContent.includes(\"Couldn't read this page\")")
    assert page.is_visible("#tab-dreamlist") and page.is_hidden("#tab-linkedin")
    assert page.evaluate("window.__fetches") == ["http://127.0.0.1:8000/dreamlist/clip/read"]
    page.focus("#tab-btn-dreamlist")
    page.keyboard.press("ArrowRight")                                                        # arrow keys move between tabs
    assert page.is_visible("#tab-linkedin") and page.evaluate("document.activeElement.id") == "tab-btn-linkedin"
    page.keyboard.press("ArrowLeft")
    assert page.is_visible("#tab-dreamlist")
    assert page.evaluate("window.__fetches.filter((u) => u.endsWith('/dreamlist/clip/read')).length") == 1   # read once, not on every switch
    page.close()


def test_a_note_sent_from_linkedin_s_shadow_root_dialog_is_reported_once(browser):
    page = open_page(browser, "https://www.linkedin.com/in/bam-lee-1/?pending=no", SHADOW_PROFILE)
    page.click("#connect")
    page.fill("#note", "Hi Bam, loved your talk!")                     # Playwright's CSS reaches into the shadow root
    page.click("#send")
    [msg] = wait_sent(page)
    assert msg["person"] == BAM and "loved your talk" not in json.dumps(msg)
    page.close()
    page = open_page(browser, "https://www.linkedin.com/in/bam-lee-1/", SHADOW_PROFILE)   # with Pending after it
    page.click("#connect")
    page.click("#send")
    wait_sent(page)
    page.wait_for_timeout(1200)                                          # Pending afterwards isn't a second report
    assert len(sent(page)) == 1
    page.close()


def test_a_send_it_can_t_recognise_is_caught_by_pending_however_long_the_note_takes(browser):
    page = open_page(browser, "https://www.linkedin.com/in/bam-lee-1/?send=Envoyer", SHADOW_PROFILE)
    page.click("#connect")
    page.wait_for_timeout(9000)                                          # longer than the old 8-second watch
    assert sent(page) == []                                              # the dialog is open: nothing yet
    page.click("#send")
    [msg] = wait_sent(page)
    assert msg["person"] == BAM
    page.close()


def test_a_dismissed_shadow_dialog_and_an_old_pending_report_nothing(browser):
    page = open_page(browser, "https://www.linkedin.com/in/bam-lee-1/", SHADOW_PROFILE)
    page.click("#connect")
    page.click("#dismiss")
    page.wait_for_timeout(1500)                                          # Old Friend's Pending was there before
    assert sent(page) == []
    page.close()


def test_connect_from_the_more_menu_is_reported(browser):
    page = open_page(browser, "https://www.linkedin.com/in/pat-kim/", MENU_PROFILE)
    page.wait_for_timeout(1200)                                          # the page as it opened: no Pending
    page.click("#more")
    page.click("#menu-connect span")                                     # the text inside the menu item
    [msg] = wait_sent(page)
    assert msg["person"] == PAT
    page.wait_for_timeout(1500)
    assert len(sent(page)) == 1                                          # the profile watch doesn't report it again
    page.close()


def test_a_pending_that_appears_on_a_profile_is_reported_even_unseen(browser):
    page = open_page(browser, "https://www.linkedin.com/in/pat-kim/", MENU_PROFILE)
    page.wait_for_timeout(1200)
    page.evaluate("sendSomehow()")
    [msg] = wait_sent(page)
    assert msg["person"] == PAT
    page.close()


def test_a_pending_already_there_or_with_live_off_reports_nothing(browser):
    page = open_page(browser, "https://www.linkedin.com/in/pat-kim/?pending=already", MENU_PROFILE)
    page.wait_for_timeout(2500)
    assert sent(page) == []
    page.close()
    page = open_page(browser, "https://www.linkedin.com/in/pat-kim/", MENU_PROFILE, live=False)
    page.wait_for_timeout(1200)
    page.click("#more")
    page.click("#menu-connect")
    page.wait_for_timeout(2500)
    assert sent(page) == []
    page.close()
