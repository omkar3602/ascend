// Leads board: Review & send / View thread / Read reply open the message in a
// drawer over the board instead of leaving for the inbox. Sending or
// discarding there reloads the board so the card moves to its new column.
(function () {
  var drawer = document.getElementById("drawer");
  if (!drawer) return;
  var body = document.getElementById("drawer-body");
  var fullLink = document.getElementById("drawer-full");
  var paneUrl = null;
  var changed = false;

  function open(url, href) {
    paneUrl = url;
    fullLink.href = href;
    body.innerHTML = '<div class="drawer-loading muted"><span class="spinner"></span> Loading…</div>';
    drawer.hidden = false;
    document.body.classList.add("drawer-open");
    return ES.fetchHtml(url).then(function (html) { body.innerHTML = html; }, function () {
      body.innerHTML = '<div class="error-msg">Couldn\'t load this message.</div>';
    });
  }

  function close() {
    drawer.hidden = true;
    document.body.classList.remove("drawer-open");
    body.innerHTML = "";
    // A saved edit changes the card's subject line; refresh so it's current.
    if (changed) window.location.reload();
  }

  document.addEventListener("click", function (e) {
    var link = e.target.closest("[data-open-pane]");
    if (link) {
      e.preventDefault();
      open(link.getAttribute("data-open-pane"), link.getAttribute("href"));
      return;
    }
    if (e.target.closest("[data-close-drawer]")) close();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !drawer.hidden) close();
  });

  ES.bindPane({
    onSaved: function () { changed = true; },
    onDone: function () { window.location.reload(); },
    refresh: function () { if (paneUrl) ES.fetchHtml(paneUrl).then(function (html) { body.innerHTML = html; }); },
  });
})();

// Close the "Add leads" menu on an outside click.
document.addEventListener("click", function (e) {
  var menu = document.querySelector(".add-menu[open]");
  if (menu && !menu.contains(e.target)) menu.removeAttribute("open");
});
