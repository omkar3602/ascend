// Company page: poll an in-progress search or draft batch and reload when it
// finishes; drive the recruiter/role selection form.
(function () {
  var status = document.getElementById("run-status");
  if (status && status.getAttribute("data-active") === "true") {
    var url = status.getAttribute("data-status-url");
    var banner = document.querySelector(".active-banner");
    var labels = {
      contacts: "new contacts", openings: "openings",
      selected: "selected", emails: "emails found", drafts: "drafts"
    };
    ES.poll(function () {
      return ES.get(url).then(function (data) {
        if (!data.active) { window.location.reload(); return false; }
        if (banner && data.counts) {
          Object.keys(data.counts).forEach(function (key) {
            var el = banner.querySelector('[data-count="' + key + '"]');
            if (el) el.textContent = data.counts[key] + " " + labels[key];
          });
        }
        return true;
      });
    }, 2500);
  }

  var form = document.getElementById("draft-form");
  if (!form) return;
  var checks = Array.prototype.slice.call(form.querySelectorAll(".contact-check"));
  var checkAll = document.getElementById("check-all");
  var submit = document.getElementById("draft-submit");
  var countEl = document.getElementById("selected-count");
  var hint = document.getElementById("draft-hint");
  var warnAbove = parseInt(form.getAttribute("data-warn-above") || "10", 10);
  var jobRunning = status && status.getAttribute("data-active") === "true";

  function selected() { return checks.filter(function (c) { return c.checked; }); }

  function refresh() {
    var n = selected().length;
    var selectable = checks.filter(function (c) { return !c.disabled; });
    countEl.textContent = n;
    submit.disabled = n === 0 || jobRunning;
    if (checkAll) {
      checkAll.checked = n > 0 && n === selectable.length;
      checkAll.indeterminate = n > 0 && n < selectable.length;
    }
    if (n === 0) {
      hint.textContent = "Tick at least one recruiter.";
    } else if (n > warnAbove) {
      hint.textContent = n + " is a lot of cold emails for one company - consider a smaller set.";
    } else {
      hint.textContent = "Drafts " + n + " email" + (n === 1 ? "" : "s") + ".";
    }
    form.querySelectorAll(".role-option").forEach(function (opt) {
      opt.classList.toggle("selected", opt.querySelector("input").checked);
    });
  }

  function setAll(on) { checks.forEach(function (c) { if (!c.disabled) c.checked = on; }); refresh(); }

  form.addEventListener("change", refresh);

  // The resume dropdown follows the role picker (each role suggests the
  // library resume matching its title) until you pick a resume yourself.
  var resumeSelect = document.getElementById("resume-select");
  var resumeTouched = false;
  if (resumeSelect) {
    resumeSelect.addEventListener("change", function () { resumeTouched = true; });
    form.addEventListener("change", function (e) {
      if (resumeTouched || e.target.name !== "opening_id") return;
      var suggested = e.target.getAttribute("data-resume");
      if (suggested) resumeSelect.value = suggested;
    });
  }
  if (checkAll) checkAll.addEventListener("change", function () { setAll(checkAll.checked); });
  form.parentNode.addEventListener("click", function (e) {
    var a = e.target.closest("[data-action]");
    if (!a) return;
    if (a.getAttribute("data-action") === "select-all") { e.preventDefault(); setAll(true); }
    if (a.getAttribute("data-action") === "select-none") { e.preventDefault(); setAll(false); }
  });
  // "Use a generic persuasion line" reveals an editable box holding exactly
  // what that generic email would say - fetched from the server (it needs
  // the real profile data) whenever the box is checked or "reset" is
  // clicked, using whichever role/tone is currently selected.
  var skipPersuasion = form.querySelector('input[name="skip_persuasion"]');
  var overrideBox = document.getElementById("body-override-box");
  var overrideText = document.getElementById("body-override-text");
  var overrideStatus = document.getElementById("body-override-status");
  var toneSelect = document.getElementById("draft-tone");

  function fetchDefaultBody() {
    if (!overrideBox) return;
    var url = overrideBox.getAttribute("data-preview-url");
    var role = form.querySelector('input[name="opening_id"]:checked');
    var params = [];
    if (role && role.value) params.push("opening_id=" + encodeURIComponent(role.value));
    if (toneSelect) params.push("tone=" + encodeURIComponent(toneSelect.value));
    if (resumeSelect) params.push("resume=" + encodeURIComponent(resumeSelect.value));
    if (params.length) url += "?" + params.join("&");
    overrideStatus.textContent = "Loading the default text…";
    ES.get(url).then(function (data) {
      if (data.error) { overrideStatus.textContent = data.error; return; }
      overrideText.value = data.body;
      overrideStatus.textContent = "";
    });
  }

  if (skipPersuasion && overrideBox) {
    skipPersuasion.addEventListener("change", function () {
      overrideBox.hidden = !skipPersuasion.checked;
      if (skipPersuasion.checked && !overrideText.value) fetchDefaultBody();
    });
    overrideBox.addEventListener("click", function (e) {
      var a = e.target.closest('[data-action="reset-body-override"]');
      if (!a) return;
      e.preventDefault();
      fetchDefaultBody();
    });
  }

  form.addEventListener("submit", function (e) {
    var n = selected().length;
    if (n === 0) { e.preventDefault(); return; }
    var role = form.querySelector('input[name="opening_id"]:checked');
    var roleLabel = role && role.value ? role.closest(".role-option").querySelector(".role-title").textContent : "general outreach";
    if (!window.confirm("Draft emails for " + n + " recruiter" + (n === 1 ? "" : "s") + " about " + roleLabel + "? Their emails will be revealed now.")) {
      e.preventDefault();
    }
  });
  refresh();
})();
