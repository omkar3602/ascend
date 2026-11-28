// Back links (#45): a page opened with ?back=... keeps it when you save a form
// on it, so its "←" still goes where you came from. The server carries it on
// through the redirect back to the same page (core/web.py).
(function () {
  var back = new URLSearchParams(window.location.search).get("back");
  if (!back || back.charAt(0) !== "/" || back.charAt(1) === "/") return;
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement) || (form.method || "").toLowerCase() !== "post" || form.elements.namedItem("back")) return;
    var input = document.createElement("input");
    input.type = "hidden";
    input.name = "back";
    input.value = back;
    form.appendChild(input);
  }, true);
})();
