// DreamList: drag a card to another stage (laptop), and selects that save on change.
(function () {
  let dragged = null;
  document.querySelectorAll(".dl-card[draggable]").forEach((card) => {
    card.addEventListener("dragstart", (e) => { dragged = card; card.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    card.addEventListener("dragend", () => { card.classList.remove("dragging"); dragged = null; });
  });
  document.querySelectorAll(".dl-col").forEach((col) => {
    col.addEventListener("dragover", (e) => { if (dragged) { e.preventDefault(); col.classList.add("drop-here"); } });
    col.addEventListener("dragleave", () => col.classList.remove("drop-here"));
    col.addEventListener("drop", async (e) => {
      e.preventDefault();
      col.classList.remove("drop-here");
      if (!dragged || dragged.closest(".dl-col") === col) return;
      const body = new URLSearchParams({ stage: col.dataset.stage });
      const resp = await fetch(dragged.dataset.stageUrl, { method: "POST", body, headers: { "X-Requested-With": "fetch", Accept: "application/json" } });
      if (resp.ok) window.location.reload();
    });
  });
  document.querySelectorAll("select[data-autosubmit]").forEach((s) => s.addEventListener("change", () => s.form.submit()));
  document.querySelectorAll("form[data-confirm]").forEach((f) => f.addEventListener("submit", (e) => { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); }));
})();
