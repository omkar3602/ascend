// Import preview page: "Use a generic persuasion line" reveals an editable
// box holding exactly what that generic email would say for the (single)
// company/opening this import is about - same pattern as companies.js's
// version of this, just without a per-recipient role radio to read from
// (there's at most one group here; the preview page only offers the box
// when there is exactly one).
(function () {
  var form = document.querySelector('form[action*="/import/confirm"]');
  if (!form) return;

  var skipPersuasion = form.querySelector('input[name="skip_persuasion"]');
  var overrideBox = document.getElementById("body-override-box");
  var unavailableNote = document.getElementById("body-override-unavailable");
  var overrideText = document.getElementById("import-body-override-text");
  var overrideStatus = document.getElementById("import-body-override-status");
  var toneSelect = document.getElementById("import-draft-tone");

  if (!skipPersuasion) return;

  function fetchDefaultBody() {
    if (!overrideBox) return;
    var url = overrideBox.getAttribute("data-preview-url");
    var params = ["company=" + encodeURIComponent(overrideBox.getAttribute("data-company") || "")];
    var title = overrideBox.getAttribute("data-title");
    if (title) params.push("title=" + encodeURIComponent(title));
    if (toneSelect) params.push("tone=" + encodeURIComponent(toneSelect.value));
    overrideStatus.textContent = "Loading the default text…";
    ES.get(url + "?" + params.join("&")).then(function (data) {
      if (data.error) { overrideStatus.textContent = data.error; return; }
      overrideText.value = data.body;
      overrideStatus.textContent = "";
    });
  }

  skipPersuasion.addEventListener("change", function () {
    if (overrideBox) {
      overrideBox.hidden = !skipPersuasion.checked;
      if (skipPersuasion.checked && !overrideText.value) fetchDefaultBody();
    } else if (unavailableNote) {
      unavailableNote.hidden = !skipPersuasion.checked;
    }
  });

  if (overrideBox) {
    overrideBox.addEventListener("click", function (e) {
      var a = e.target.closest('[data-action="reset-body-override"]');
      if (!a) return;
      e.preventDefault();
      fetchDefaultBody();
    });
  }
})();
