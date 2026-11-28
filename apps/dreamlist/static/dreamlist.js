// DreamList's board: cards move by their six-dot handle (core/static/kanban.js,
// the same as LeadPursuit's) or their dropdown, in place; plus selects that save on change.
(function () {
  const live = document.getElementById("board-live");

  // Swap in the fresh columns, keeping where you'd scrolled to.
  async function refresh() {
    const resp = await fetch(window.location.pathname);
    const fresh = new DOMParser().parseFromString(await resp.text(), "text/html").getElementById("board-live");
    if (!resp.ok || !fresh) return window.location.reload();
    const left = live.querySelector(".kanban").scrollLeft;
    live.innerHTML = fresh.innerHTML;
    live.querySelector(".kanban").scrollLeft = left;
  }

  async function moveCard(card, stage) {
    const resp = await fetch(card.dataset.stageUrl, { method: "POST", body: new URLSearchParams({ stage }),
      headers: { "X-Requested-With": "fetch", Accept: "application/json" } }).catch(() => null);
    if (resp && resp.ok) refresh(); else window.location.reload();   // a failed move: show the board as it really is
  }

  if (live) {
    window.kanbanDrag({ onStart() {}, onEnd() {}, onCancel() {}, onDrop: moveCard });
    // On a phone the columns swipe sideways: after a move (?stage=), start at that column.
    const col = new URLSearchParams(window.location.search).has("stage") && document.getElementById(live.dataset.current);
    const kanban = live.querySelector(".kanban");
    if (col) kanban.scrollLeft += col.getBoundingClientRect().left - kanban.getBoundingClientRect().left - 16;
  }

  document.addEventListener("change", (e) => {
    const cardSelect = e.target.closest("select[data-card-stage]");
    if (cardSelect) { cardSelect.blur(); moveCard(cardSelect.closest(".kcard"), cardSelect.value); return; }
    const select = e.target.closest("select[data-autosubmit]");
    if (select) select.form.submit();
  });
  document.addEventListener("submit", (e) => {
    const form = e.target.closest("form[data-confirm]");
    if (form && !window.confirm(form.dataset.confirm)) e.preventDefault();
  });

  // "Add an opening" closes on a click outside it, or Esc, like LeadPursuit's Add a lead (#49).
  document.addEventListener("click", (e) => {
    document.querySelectorAll(".add-menu[open]").forEach((panel) => { if (!panel.contains(e.target)) panel.removeAttribute("open"); });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") document.querySelectorAll(".add-menu[open]").forEach((panel) => panel.removeAttribute("open"));
  });
})();
