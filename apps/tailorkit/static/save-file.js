// Save PDF / Save Word on phones (issues #43, #44).
//
// In the iPhone home-screen app a download link opens the file full screen,
// with no browser bar and so no way back. On a touch screen that can share
// files, the buttons marked data-save-file open the share sheet instead (Save
// to Files, AirDrop, Mail, Word...) and you stay in the app. Laptops keep the
// normal download.
//
// The file is fetched when the page loads: iOS only opens the share sheet
// straight after a tap, so there's no time to fetch it then. If sharing
// fails, a PDF falls back to the in-app viewer, which has a way back.
(function () {
  if (!window.matchMedia("(pointer: coarse)").matches || !navigator.canShare) return;

  document.querySelectorAll("[data-save-file]").forEach(function (button) {
    var name = button.dataset.filename;
    var type = button.dataset.type;
    try {
      if (!navigator.canShare({ files: [new File([""], name, { type: type })] })) return;
    } catch (e) {
      return;
    }

    var file = null;
    var ready = fetch(button.href, { credentials: "same-origin" })
      .then(function (resp) {
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.blob();
      })
      .then(function (blob) {
        file = new File([blob], name, { type: type });
        return file;
      });
    ready.catch(function () {});

    if (button.dataset.phoneLabel) button.textContent = button.dataset.phoneLabel;

    button.addEventListener("click", function (event) {
      event.preventDefault();
      var share = file
        ? navigator.share({ files: [file], title: name })
        : ready.then(function (f) { return navigator.share({ files: [f], title: name }); });
      share.catch(function (err) {
        if (err && err.name === "AbortError") return;   // you closed the share sheet
        if (button.dataset.fallback) {
          window.location.href = button.dataset.fallback;
        } else {
          var note = document.createElement("span");
          note.className = "muted small save-note";
          note.textContent = "Couldn't open the share sheet. Try again in a moment.";
          if (!button.parentNode.querySelector(".save-note")) button.after(note);
        }
      });
    });
  });
})();
