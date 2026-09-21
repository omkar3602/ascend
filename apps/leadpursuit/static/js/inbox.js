// Inbox: click a row to load its reading pane in place (desktop), send /
// save / discard from the pane, check for replies on demand, and poll an
// open sent message for new replies.
(function () {
  var root = document.getElementById("inbox");
  if (!root) return;
  var paneEl = document.getElementById("pane");
  var desktop = window.matchMedia("(min-width: 901px)");
  var stopThreadPoll = null;

  function currentPane() { return paneEl.querySelector(".pane"); }

  function loadPane(url, pushUrl) {
    return ES.fetchHtml(url).then(function (html) {
      paneEl.innerHTML = html;
      document.body.classList.add("has-selection");
      if (pushUrl) history.pushState({ paneUrl: url }, "", pushUrl);
      watchThread();
    });
  }

  function refreshPane() {
    var pane = currentPane();
    if (pane) return loadPane(pane.getAttribute("data-pane-url"));
    return Promise.resolve();
  }

  function selectRow(id) {
    document.querySelectorAll(".msg-row").forEach(function (row) {
      row.classList.toggle("active", row.getAttribute("data-message-id") === String(id));
    });
  }

  // Row click -> swap pane in place on wide screens; full navigation on phones
  // so the back button behaves like a real mail client.
  document.addEventListener("click", function (e) {
    var row = e.target.closest(".msg-row");
    if (!row || !desktop.matches) return;
    e.preventDefault();
    selectRow(row.getAttribute("data-message-id"));
    loadPane(row.getAttribute("data-pane-url"), row.getAttribute("href"));
  });

  window.addEventListener("popstate", function (e) {
    if (e.state && e.state.paneUrl) loadPane(e.state.paneUrl);
  });

  // Save draft via fetch so the pane doesn't reload and lose scroll position.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest(".edit-form");
    if (!form) return;
    e.preventDefault();
    var btn = form.querySelector('button[type="submit"]');
    ES.busy(btn, true);
    ES.post(form.getAttribute("action"), new FormData(form)).then(function (data) {
      ES.busy(btn, false);
      if (data.ok) { ES.toast("Draft saved"); updateRowFromForm(form); }
      else ES.toast(data.error || "Couldn't save", "error");
    });
  });

  function updateRowFromForm(form) {
    var pane = form.closest(".pane");
    var row = document.querySelector('.msg-row[data-message-id="' + pane.getAttribute("data-message-id") + '"]');
    if (!row) return;
    var subject = form.querySelector('[name="subject"]').value;
    var body = form.querySelector('[name="body_text"]').value;
    row.querySelector(".msg-subject").textContent = subject;
    row.querySelector(".msg-snippet").textContent = body.slice(0, 110) + (body.length > 110 ? "…" : "");
  }

  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-action]");
    if (!btn) return;
    var action = btn.getAttribute("data-action");
    var pane = btn.closest(".pane");

    if (action === "send" && pane) {
      var form = pane.querySelector(".edit-form");
      if (!window.confirm("Send this email now?")) return;
      ES.busy(btn, true);
      // Save any edits first so what's sent is what's on screen.
      var save = form ? ES.post(form.getAttribute("action"), new FormData(form)) : Promise.resolve({ ok: true });
      save.then(function (saved) {
        if (!saved.ok) throw new Error(saved.error || "Couldn't save edits");
        return ES.post(pane.getAttribute("data-send-url"));
      }).then(function (data) {
        if (data.ok) { ES.toast("Sent"); removeRowAndReload(pane); }
        else { ES.toast(data.message || data.error || "Send failed", "error"); refreshPane(); }
      }).catch(function (err) {
        ES.busy(btn, false);
        ES.toast(err.message, "error");
      });
    }

    if (action === "discard" && pane) {
      if (!window.confirm("Discard this draft?")) return;
      ES.busy(btn, true);
      ES.post(pane.getAttribute("data-discard-url")).then(function (data) {
        if (data.ok) { ES.toast("Discarded"); removeRowAndReload(pane); }
        else { ES.busy(btn, false); ES.toast(data.error || "Couldn't discard", "error"); }
      });
    }

    if (action === "check-replies") {
      ES.busy(btn, true);
      ES.post(root.getAttribute("data-check-url")).then(function (data) {
        ES.busy(btn, false);
        if (!data.ok) { ES.toast(data.error || "Check failed", "error"); return; }
        ES.toast(data.new_replies ? data.new_replies + " new repl" + (data.new_replies === 1 ? "y" : "ies") : "No new replies");
        if (data.new_replies) window.location.reload();
      });
    }
  });

  function removeRowAndReload(pane) {
    var id = pane.getAttribute("data-message-id");
    var row = document.querySelector('.msg-row[data-message-id="' + id + '"]');
    if (row) row.remove();
    // The message moved folders; a reload keeps counts and the list honest.
    window.location.href = root.getAttribute("data-inbox-url");
  }

  // While a sent message is open, look for new thread messages every 30s.
  function watchThread() {
    if (stopThreadPoll) { stopThreadPoll(); stopThreadPoll = null; }
    var pane = currentPane();
    if (!pane || pane.getAttribute("data-status") !== "sent") return;
    var url = pane.getAttribute("data-thread-status-url");
    var known = pane.querySelectorAll(".thread-msg").length;
    stopThreadPoll = ES.poll(function () {
      if (!document.contains(pane)) return false;
      return ES.get(url).then(function (data) {
        if (data.message_count > known) { refreshPane(); return false; }
        return true;
      });
    }, 30000);
  }

  watchThread();

  // Live inbox: the list and folder counts refresh on their own - a batch
  // finishing or a reply landing shows up here without a manual reload.
  // The reading pane is left alone; only the list swaps.
  var listSlot = document.getElementById("list-slot");
  var listCountEl = document.getElementById("list-count");
  var selectedId = root.getAttribute("data-selected-id") || "";
  var lastSignature = null;

  var origSelectRow = selectRow;
  selectRow = function (id) { selectedId = String(id); origSelectRow(id); };

  function listUrl() {
    var base = root.getAttribute("data-list-url");
    return base + (selectedId ? (base.indexOf("?") === -1 ? "?" : "&") + "selected=" + encodeURIComponent(selectedId) : "");
  }

  function refreshList() {
    if (!listSlot) return Promise.resolve();
    return ES.fetchHtml(listUrl()).then(function (html) { listSlot.innerHTML = html; });
  }

  function applyCounts(counts) {
    Object.keys(counts).forEach(function (key) {
      var el = document.querySelector('.folder[href*="folder=' + key + '"] .folder-count');
      if (el) el.textContent = counts[key];
    });
    var folder = root.getAttribute("data-folder");
    if (listCountEl && counts[folder] !== undefined) listCountEl.textContent = counts[folder];
  }

  if (listSlot) {
    ES.poll(function () {
      if (document.visibilityState === "hidden") return true;
      return ES.get(root.getAttribute("data-live-status-url")).then(function (data) {
        applyCounts(data.counts || {});
        if (data.signature && data.signature !== lastSignature) {
          var firstRun = lastSignature === null;
          lastSignature = data.signature;
          if (!firstRun) return refreshList().then(function () { return true; });
        }
        return true;
      });
    }, 8000);
  }
})();
