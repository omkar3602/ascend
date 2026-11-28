// DreamList: move cards by lane menu or drag, and save detail fields on change.
(function () {
  let dragged = null;
  document.querySelectorAll(".dl-card[draggable]").forEach((card) => {
    card.addEventListener("dragstart", (e) => { dragged = card; card.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    card.addEventListener("dragend", () => { card.classList.remove("dragging"); dragged = null; });
  });
  const board = document.querySelector(".dl-board");
  if (board && !window.location.hash) {
    const lane = document.getElementById(`dl-lane-${board.dataset.currentLane}`);
    board.scrollLeft = lane.offsetLeft - board.firstElementChild.offsetLeft;
  }

  async function moveCard(card, stage) {
    const error = document.querySelector(".dl-move-error");
    error.hidden = true;
    try {
      const body = new URLSearchParams({ stage });
      const response = await fetch(card.dataset.stageUrl, {
        method: "POST", body, headers: { "X-Requested-With": "fetch", Accept: "application/json" },
      });
      if (response.ok) {
        const location = new URL(window.location.href);
        location.searchParams.set("stage", stage);
        location.hash = "";
        window.location.assign(location);
        return;
      }
    } catch {
      // Show the same recovery message for network and server failures.
    }
    error.hidden = false;
  }

  document.querySelectorAll(".dl-board .kanban-col").forEach((col) => {
    col.addEventListener("dragover", (e) => {
      if (!dragged || dragged.closest(".kanban-col") === col) return;
      e.preventDefault();
      col.classList.add("drop-here");
    });
    col.addEventListener("dragleave", (e) => {
      if (!col.contains(e.relatedTarget)) col.classList.remove("drop-here");
    });
    col.addEventListener("drop", (e) => {
      e.preventDefault();
      col.classList.remove("drop-here");
      if (!dragged || dragged.closest(".kanban-col") === col) return;
      moveCard(dragged, col.dataset.lane);
    });
  });

  document.querySelectorAll("[data-lane-select]").forEach((select) => {
    select.addEventListener("change", () => {
      const stage = select.value;
      const card = select.closest(".dl-card");
      select.value = card.closest(".kanban-col").dataset.lane;
      moveCard(card, stage);
    });
  });

  document.querySelectorAll("select[data-autosubmit]").forEach((s) => s.addEventListener("change", () => s.form.submit()));
  document.querySelectorAll("form[data-confirm]").forEach((f) => f.addEventListener("submit", (e) => { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); }));

  // Close the add form on an outside click or Escape.
  document.addEventListener("click", (e) => {
    document.querySelectorAll(".dl-add[open]").forEach((panel) => { if (!panel.contains(e.target)) panel.removeAttribute("open"); });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    document.querySelectorAll(".dl-add[open]").forEach((panel) => {
      if (panel.contains(document.activeElement)) panel.querySelector("summary").focus();
      panel.removeAttribute("open");
    });
  });
})();
