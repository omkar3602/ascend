// Leads board and lead page.
//  - A lead's name opens it in a drawer over the board.
//  - Forms in a lead pane post with fetch and reload the pane in place; on
//    the full lead page they submit normally.
//  - Cards move between columns by dragging the ⋮⋮ handle in their top-right
//    corner (mouse or touch), or with the card's dropdown.
//  - The board stays live: it polls /leads/live (which also moves due
//    follow-ups to Follow up) and swaps in fresh columns when anything
//    changed - no page reload. It waits while you're in the middle of
//    something (drawer open, a card form open or focused, a drag).
(function () {
  var drawer = document.getElementById("drawer");
  var body = document.getElementById("drawer-body");
  var fullLink = document.getElementById("drawer-full");
  var live = document.getElementById("board-live");
  var paneUrl = null;
  var changed = false;
  var dragged = null;
  var pending = false;

  // --- live board --------------------------------------------------------

  function busy() {
    if (dragged || (drawer && !drawer.hidden)) return true;
    if (document.querySelector(".add-menu[open]")) return true;
    if (live.querySelector("details[open]")) return true;
    var focused = document.activeElement;
    return !!(focused && live.contains(focused) && /^(INPUT|SELECT|TEXTAREA)$/.test(focused.tagName));
  }

  function setDue(count) {
    var tag = document.getElementById("due-count");
    if (!tag) return;
    tag.textContent = count + " to follow up";
    tag.hidden = !count;
  }

  function refreshBoard() {
    if (!live) { window.location.reload(); return Promise.resolve(); }
    if (busy()) { pending = true; return Promise.resolve(); }
    pending = false;
    // Keep each column's scroll position and the board's sideways scroll.
    var kanban = live.querySelector(".kanban");
    var scrollX = kanban ? kanban.scrollLeft : 0;
    var colScroll = {};
    live.querySelectorAll(".kanban-col").forEach(function (col) {
      var cards = col.querySelector(".kanban-cards");
      if (cards) colScroll[col.id] = cards.scrollTop;
    });
    return fetch(live.getAttribute("data-fragment-url"), { headers: { "X-Requested-With": "fetch" } }).then(function (r) {
      var sig = r.headers.get("X-Board-Signature");
      var due = r.headers.get("X-Follow-Ups-Due");
      return r.text().then(function (html) {
        live.innerHTML = html;
        if (sig) live.setAttribute("data-signature", sig);
        if (due !== null) setDue(parseInt(due, 10) || 0);
        var k = live.querySelector(".kanban");
        if (k) k.scrollLeft = scrollX;
        Object.keys(colScroll).forEach(function (id) {
          var cards = document.querySelector("#" + id + " .kanban-cards");
          if (cards) cards.scrollTop = colScroll[id];
        });
      });
    });
  }

  if (live) {
    ES.poll(function () {
      if (document.visibilityState === "hidden") return true;
      return ES.get(live.getAttribute("data-live-url")).then(function (data) {
        if (data.moved) ES.toast(data.moved + " lead" + (data.moved === 1 ? "" : "s") + " moved to Follow up");
        if (pending || (data.signature && data.signature !== live.getAttribute("data-signature"))) {
          return refreshBoard().then(function () { return true; });
        }
        return true;
      });
    }, 20000);
    // Coming back to the tab: check right away rather than waiting.
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState !== "visible") return;
      ES.get(live.getAttribute("data-live-url")).then(function (data) {
        if (data.signature !== live.getAttribute("data-signature")) refreshBoard();
      });
    });
  }

  function moveCard(card, stage) {
    var data = new FormData();
    data.append("stage", stage);
    return ES.post(card.getAttribute("data-stage-url"), data).then(function (res) {
      if (!res.ok) { ES.toast(res.message || "Couldn't move it", "error"); }
      return refreshBoard();
    });
  }

  // --- drawer ------------------------------------------------------------

  function show(url) {
    paneUrl = url;
    return ES.fetchHtml(url).then(function (html) { body.innerHTML = html; }, function () {
      body.innerHTML = '<div class="error-msg">Couldn\'t load this.</div>';
    });
  }

  function open(url, href) {
    if (!drawer) { window.location.href = href; return; }
    fullLink.href = href;
    body.innerHTML = '<div class="drawer-loading muted"><span class="spinner"></span> Loading…</div>';
    drawer.hidden = false;
    document.body.classList.add("drawer-open");
    show(url);
  }

  function close() {
    drawer.hidden = true;
    document.body.classList.remove("drawer-open");
    body.innerHTML = "";
    if (changed || pending) { changed = false; refreshBoard(); }
  }

  document.addEventListener("click", function (e) {
    var link = e.target.closest("[data-open-pane]");
    if (link && drawer) {
      e.preventDefault();
      open(link.getAttribute("data-open-pane"), link.getAttribute("href"));
      return;
    }
    if (e.target.closest("[data-close-drawer]")) close();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && drawer && !drawer.hidden) close();
  });

  // Lead-pane forms inside the drawer: post, then reload the pane.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest(".lead-form");
    if (!form || e.defaultPrevented || !drawer || !drawer.contains(form)) return;
    e.preventDefault();
    var btn = form.querySelector('button[type="submit"]');
    ES.busy(btn, true);
    ES.post(form.getAttribute("action"), new FormData(form)).then(function (data) {
      ES.busy(btn, false);
      if (!data.ok) { ES.toast(data.message || data.error || "That didn't work", "error"); return; }
      changed = true;
      ES.toast(data.message || "Saved");
      if (data.gone) close(); else show(paneUrl);
    });
  });

  // Card forms on the board (add a person, remove a company):
  // post with fetch and refresh the columns instead of reloading.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("#board-live form");
    if (!form || e.defaultPrevented) return;
    e.preventDefault();
    var btn = form.querySelector('button[type="submit"]');
    ES.busy(btn, true);
    ES.post(form.getAttribute("action"), new FormData(form)).then(function (data) {
      ES.busy(btn, false);
      ES.toast(data.message || data.error || (data.ok ? "Done" : "That didn't work"), data.ok ? undefined : "error");
      if (data.ok && form.hasAttribute("data-redirect")) { window.location.href = form.getAttribute("data-redirect"); return; }
      if (data.ok) {
        var details = form.closest("details");
        if (details) details.removeAttribute("open");
        if (document.activeElement) document.activeElement.blur();
        refreshBoard();
      }
    });
  });

  document.addEventListener("change", function (e) {
    // Stage dropdown in a lead pane submits on change.
    var select = e.target.closest("select[data-autosubmit]");
    if (select) { select.form.requestSubmit(); return; }
    // Stage dropdown on a board card: move it in place.
    var cardSelect = e.target.closest("select[data-card-stage]");
    if (cardSelect) {
      cardSelect.blur();
      moveCard(cardSelect.closest(".kcard"), cardSelect.value);
    }
  });

  // --- drag between columns, from the card's handle ----------------------
  // Pointer events rather than HTML5 drag-and-drop so it works with touch
  // too. A floating copy of the card follows the pointer; the board scrolls
  // sideways when you hold it near an edge (phones show one column at a
  // time). Listeners are on document so they survive a board refresh.
  var drag = null;
  var EDGE = 48, STEP = 14, THRESHOLD = 4;

  function columnAt(x, y) {
    var el = document.elementFromPoint(x, y);
    return el && el.closest ? el.closest("#board-live .kanban-col") : null;
  }

  function clearTargets(except) {
    document.querySelectorAll(".drop-target").forEach(function (c) { if (c !== except) c.classList.remove("drop-target"); });
  }

  function autoScroll() {
    if (!drag || !drag.ghost) return;
    var kanban = document.querySelector("#board-live .kanban");
    if (kanban) {
      var r = kanban.getBoundingClientRect();
      if (drag.x < r.left + EDGE) kanban.scrollLeft -= STEP;
      else if (drag.x > r.right - EDGE) kanban.scrollLeft += STEP;
    }
    var col = columnAt(drag.x, drag.y);
    clearTargets(col);
    if (col) col.classList.add("drop-target");
  }

  document.addEventListener("pointerdown", function (e) {
    var handle = e.target.closest && e.target.closest("#board-live [data-drag-handle]");
    if (!handle || (e.pointerType === "mouse" && e.button !== 0)) return;
    e.preventDefault();
    var card = handle.closest(".kcard");
    var r = card.getBoundingClientRect();
    drag = { card: card, handle: handle, id: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top,
             width: r.width, x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY, ghost: null, timer: null };
    handle.setPointerCapture(e.pointerId);
    dragged = card;
  });

  document.addEventListener("pointermove", function (e) {
    if (!drag || e.pointerId !== drag.id) return;
    drag.x = e.clientX; drag.y = e.clientY;
    if (!drag.ghost) {
      if (Math.abs(drag.x - drag.x0) + Math.abs(drag.y - drag.y0) < THRESHOLD) return;
      var ghost = drag.card.cloneNode(true);
      ghost.classList.add("kcard-ghost");
      ghost.style.width = drag.width + "px";
      document.body.appendChild(ghost);
      drag.ghost = ghost;
      drag.card.classList.add("dragging");
      document.body.classList.add("is-dragging");
      drag.timer = setInterval(autoScroll, 16);
    }
    drag.ghost.style.transform = "translate(" + (drag.x - drag.dx) + "px," + (drag.y - drag.dy) + "px) rotate(1.5deg)";
  });

  function endDrag(e, cancelled) {
    if (!drag || e.pointerId !== drag.id) return;
    var d = drag;
    drag = null;
    dragged = null;
    clearInterval(d.timer);
    clearTargets(null);
    document.body.classList.remove("is-dragging");
    if (d.handle.hasPointerCapture && d.handle.hasPointerCapture(e.pointerId)) d.handle.releasePointerCapture(e.pointerId);
    if (!d.ghost) return;  // just a tap on the handle
    d.ghost.remove();
    d.card.classList.remove("dragging");
    var col = cancelled ? null : columnAt(e.clientX, e.clientY);
    if (col && col !== d.card.closest(".kanban-col")) {
      // Move it right away so it feels instant; the refresh tidies up.
      var cards = col.querySelector(".kanban-cards");
      var empty = cards.querySelector(".kanban-empty");
      if (empty) empty.remove();
      cards.insertBefore(d.card, cards.firstChild);
      moveCard(d.card, col.getAttribute("data-stage"));
    } else if (pending) {
      refreshBoard();
    }
  }
  document.addEventListener("pointerup", function (e) { endDrag(e, false); });
  document.addEventListener("pointercancel", function (e) { endDrag(e, true); });
})();

// Floating panels close on a click outside them, or Esc: the board's "Add a
// lead" menu and, on a company page, "+ Add a person" (#49). On document, so
// it keeps working after the live refresh swaps the people list.
var FLOATING_PANELS = ".add-menu[open], .inline-add[open]";
document.addEventListener("click", function (e) {
  document.querySelectorAll(FLOATING_PANELS).forEach(function (panel) {
    if (!panel.contains(e.target)) panel.removeAttribute("open");
  });
});
document.addEventListener("keydown", function (e) {
  if (e.key !== "Escape") return;
  document.querySelectorAll(FLOATING_PANELS).forEach(function (panel) { panel.removeAttribute("open"); });
});
