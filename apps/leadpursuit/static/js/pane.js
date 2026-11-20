// Reading-pane actions - save a draft, send, discard - shared by the inbox
// and the leads board's review drawer. Each page says what happens after:
//   onSaved(form)   a draft was saved
//   onDone(pane)    the message was sent or discarded (it changed stage)
//   refresh(pane)   a send failed, or a reply went out; reload the pane
window.ES.bindPane = function (opts) {
  // Reply to a recruiter's answer; the pane reloads to show it in the thread.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest(".reply-form");
    if (!form) return;
    e.preventDefault();
    if (!window.confirm("Send this reply now?")) return;
    var btn = form.querySelector('button[type="submit"]');
    ES.busy(btn, true);
    ES.post(form.getAttribute("action"), new FormData(form)).then(function (data) {
      if (data.ok) { ES.toast("Reply sent"); opts.refresh(form.closest(".pane")); }
      else { ES.busy(btn, false); ES.toast(data.message || data.error || "Reply failed", "error"); }
    });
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
      if (data.ok) { ES.toast("Draft saved"); if (opts.onSaved) opts.onSaved(form); }
      else ES.toast(data.error || "Couldn't save", "error");
    });
  });

  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-action]");
    if (!btn) return;
    var action = btn.getAttribute("data-action");
    var pane = btn.closest(".pane");
    if (!pane) return;

    if (action === "send") {
      var form = pane.querySelector(".edit-form");
      if (!window.confirm("Send this email now?")) return;
      ES.busy(btn, true);
      // Save any edits first so what's sent is what's on screen.
      var save = form ? ES.post(form.getAttribute("action"), new FormData(form)) : Promise.resolve({ ok: true });
      save.then(function (saved) {
        if (!saved.ok) throw new Error(saved.error || "Couldn't save edits");
        return ES.post(pane.getAttribute("data-send-url"));
      }).then(function (data) {
        if (data.ok) { ES.toast("Sent"); opts.onDone(pane); }
        else { ES.toast(data.message || data.error || "Send failed", "error"); opts.refresh(pane); }
      }).catch(function (err) {
        ES.busy(btn, false);
        ES.toast(err.message, "error");
      });
    }

    if (action === "discard") {
      if (!window.confirm("Discard this draft?")) return;
      ES.busy(btn, true);
      ES.post(pane.getAttribute("data-discard-url")).then(function (data) {
        if (data.ok) { ES.toast("Discarded"); opts.onDone(pane); }
        else { ES.busy(btn, false); ES.toast(data.error || "Couldn't discard", "error"); }
      });
    }
  });
};
