// Discover's decisions (LeadPursuit and DreamList): Keep, Dismiss and Restore save in place, so
// the page doesn't reload and stays where you'd scrolled to (#133). Without this script the form
// posts as usual. The server's answer is the whole page; only the day tabs and the rows are taken
// from it, so an open import panel keeps what you'd typed.
(function () {
  var queue = Promise.resolve();   // one at a time, so a slow answer never undoes a newer one on screen
  var hideToast;

  function toast(text, bad) {
    var el = document.querySelector(".dv-toast");
    if (!el) {
      el = document.createElement("div");
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.className = "dv-toast" + (bad ? " dv-toast-bad" : "");
    el.textContent = text;
    el.hidden = false;
    clearTimeout(hideToast);
    hideToast = setTimeout(function () { el.hidden = true; }, 4000);
  }

  function show(page, rowId) {
    var form = document.querySelector("form.dv-decide"), fresh = page.querySelector("form.dv-decide");
    var tabs = document.querySelector(".dv-days"), freshTabs = page.querySelector(".dv-days");
    if (!form || !fresh || !freshTabs) return false;
    var row = rowId && document.getElementById(rowId);
    var top = row && row.getBoundingClientRect().top, scroll = window.scrollY;
    var box = form.querySelector(".dv-box"), left = box ? box.scrollLeft : 0;
    var focused = row && row.contains(document.activeElement);
    var ticked = Array.prototype.map.call(form.querySelectorAll("input[name=ids]:checked"), function (t) { return t.value; });

    tabs.replaceWith(freshTabs);
    form.replaceWith(fresh);

    fresh.querySelectorAll("input[name=ids]").forEach(function (t) { t.checked = ticked.indexOf(t.value) !== -1; });
    syncAll();
    if (box && fresh.querySelector(".dv-box")) fresh.querySelector(".dv-box").scrollLeft = left;
    row = rowId && document.getElementById(rowId);
    var target = row ? window.scrollY + row.getBoundingClientRect().top - top : scroll;
    window.scrollTo({ top: target, behavior: "instant" });
    if (row && focused) {
      var next = row.querySelector(".dv-decision a, .dv-decision button");
      if (next) next.focus({ preventScroll: true });
    }
    return true;
  }

  // Select all (#144): ticks every lead or opening still to review on the day shown.
  function syncAll() {
    var all = document.querySelector("form.dv-decide [data-select-all]");
    if (!all) return;
    var boxes = document.querySelectorAll("form.dv-decide input[name=ids]");
    var ticked = document.querySelectorAll("form.dv-decide input[name=ids]:checked").length;
    all.closest(".dv-all").hidden = !boxes.length;
    all.checked = boxes.length > 0 && ticked === boxes.length;
    all.indeterminate = ticked > 0 && ticked < boxes.length;
    var picked = document.querySelector("form.dv-decide [data-picked]");
    if (picked) picked.textContent = ticked ? "(" + ticked + " of " + boxes.length + ")" : "";
  }

  document.addEventListener("change", function (e) {
    if (e.target.matches("form.dv-decide [data-select-all]")) {
      var on = e.target.checked;
      document.querySelectorAll("form.dv-decide input[name=ids]").forEach(function (t) { t.checked = on; });
    }
    if (e.target.matches("form.dv-decide [data-select-all], form.dv-decide input[name=ids]")) syncAll();
  });

  document.addEventListener("submit", function (e) {
    var form = e.target, button = e.submitter;
    if (!form.matches("form.dv-decide") || !button) return;
    e.preventDefault();
    var data = new FormData(form);
    data.append(button.name, button.value);
    var row = button.closest(".dv-row"), rowId = row && row.id;
    button.disabled = true;
    queue = queue.then(function () {
      return fetch(form.getAttribute("action"), { method: "POST", body: data });   // form.action would be the buttons named "action"
    }).then(function (resp) {
      if (!resp.ok) throw new Error(resp.status);
      return resp.text().then(function (html) {
        var page = new DOMParser().parseFromString(html, "text/html");
        if (!show(page, rowId)) { window.location.assign(resp.url); return; }
        window.history.replaceState(window.history.state, "", resp.url);   // what a reload or Back should open
        var flash = page.querySelector(".flash");
        if (flash) toast(flash.textContent.trim(), flash.classList.contains("flash-error"));
      });
    }).catch(function () {
      button.disabled = false;
      toast("That didn't save. Check the connection and try again.", true);
    });
  });
  syncAll();
  window.addEventListener("pageshow", syncAll);   // Back restores ticks without a change event
})();
