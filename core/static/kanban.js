// Dragging a kanban card between columns by its six-dot handle: LeadPursuit's
// and DreamList's boards (#98; moved here from LeadPursuit). The board is
// #board-live, with .kanban, .kanban-col[data-stage] and .kcard inside it.
// Pointer events rather than HTML5 drag-and-drop so it works with touch
// too. A floating copy of the card follows the pointer; the board scrolls
// sideways when you hold it near an edge (phones show one column at a
// time). Listeners are on document so they survive a board refresh.
window.kanbanDrag = function (hooks) {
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
    hooks.onStart(card);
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
    hooks.onEnd();
    clearInterval(d.timer);
    clearTargets(null);
    document.body.classList.remove("is-dragging");
    if (d.handle.hasPointerCapture && d.handle.hasPointerCapture(e.pointerId)) d.handle.releasePointerCapture(e.pointerId);
    if (!d.ghost) return;  // just a tap on the handle
    d.ghost.remove();
    d.card.classList.remove("dragging");
    var col = cancelled ? null : columnAt(e.clientX, e.clientY);
    if (col && col !== d.card.closest(".kanban-col")) {
      // Move it right away so it feels instant; the app's refresh tidies up.
      var cards = col.querySelector(".kanban-cards");
      var empty = cards.querySelector(".kanban-empty");
      if (empty) empty.remove();
      cards.insertBefore(d.card, cards.firstChild);
      hooks.onDrop(d.card, col.getAttribute("data-stage"));
    } else {
      hooks.onCancel();
    }
  }
  document.addEventListener("pointerup", function (e) { endDrag(e, false); });
  document.addEventListener("pointercancel", function (e) { endDrag(e, true); });
};

// The Closed column: folded up under its header until you open it (#118). The state is a class on <html>, so a
// board refresh keeps it, and it's remembered on this device for each app.
(function () {
  var root = document.documentElement;
  var board = document.getElementById("board-live");
  if (!board) return;

  function sync() {
    var toggle = board.querySelector("[data-toggle-closed]");
    if (toggle) toggle.setAttribute("aria-expanded", String(root.classList.contains("show-closed")));
  }

  function show(open) {
    root.classList.toggle("show-closed", open);
    try { localStorage.setItem("ascend-closed-" + root.getAttribute("data-board"), open ? "open" : "closed"); } catch (e) {}
    sync();
  }

  board.addEventListener("click", function (e) {
    if (e.target.closest("[data-toggle-closed]")) {
      var open = !root.classList.contains("show-closed");
      show(open);
      if (open) board.querySelector(".col-closed.kanban-col").scrollIntoView({ block: "nearest", inline: "nearest" });
    } else if (e.target.closest('.kanban-jump a[href="#col-closed"]')) {
      show(true);   // before the jump itself, so there's a column to land on
    }
  }, true);
  new MutationObserver(sync).observe(board, { childList: true });
  sync();
})();
