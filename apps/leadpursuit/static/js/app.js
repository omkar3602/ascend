// Shared helpers. Every URL comes from a data attribute rendered by url_for,
// so the /leadpursuit prefix is never hardcoded here.
window.ES = (function () {
  function request(url, method, body) {
    var opts = { method: method, headers: { "X-Requested-With": "fetch", "Accept": "application/json" } };
    if (body) opts.body = body;
    return fetch(url, opts).then(function (r) {
      return r.json().then(function (data) { data._status = r.status; return data; })
        .catch(function () { return { ok: false, error: "HTTP " + r.status, _status: r.status }; });
    });
  }
  function post(url, body) { return request(url, "POST", body); }
  function get(url) { return request(url, "GET"); }

  function fetchHtml(url) {
    return fetch(url, { headers: { "X-Requested-With": "fetch" } }).then(function (r) { return r.text(); });
  }

  var toastTimer = null;
  function toast(text, kind) {
    var el = document.getElementById("toast");
    if (!el) return;
    el.textContent = text;
    el.className = "toast" + (kind === "error" ? " toast-error" : "");
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, kind === "error" ? 6000 : 3000);
  }

  function busy(btn, on) {
    if (!btn) return;
    btn.classList.toggle("is-busy", !!on);
    btn.disabled = !!on;
  }

  // Recursive setTimeout rather than setInterval so a slow response never
  // stacks up requests.
  function poll(fn, intervalMs) {
    var stopped = false;
    function tick() {
      if (stopped) return;
      Promise.resolve(fn()).then(function (keepGoing) {
        if (keepGoing !== false && !stopped) setTimeout(tick, intervalMs);
      }, function () { if (!stopped) setTimeout(tick, intervalMs); });
    }
    tick();
    return function () { stopped = true; };
  }

  // <form data-confirm="..."> asks before submitting.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("form[data-confirm]");
    if (form && !window.confirm(form.getAttribute("data-confirm"))) e.preventDefault();
  });

  // "+ DreamList" beside an opening (#131), on the board, a lead or a company page:
  // saves and turns into the card's link in place, wherever that opening shows.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest(".dl-add");
    if (!form) return;
    e.preventDefault();
    var btn = form.querySelector("button");
    busy(btn, true);
    post(form.getAttribute("action"), new FormData(form)).then(function (data) {
      busy(btn, false);
      toast(data.message || data.error || "That didn't work", data.ok ? undefined : "error");
      if (!data.ok) return;
      document.querySelectorAll('.dl-add[data-opening="' + form.getAttribute("data-opening") + '"]').forEach(function (f) { f.outerHTML = data.html; });
      document.dispatchEvent(new CustomEvent("dreamlist-added"));
    }, function () {
      busy(btn, false);
      toast("That didn't save. Check the connection and try again.", "error");
    });
  });

  return { post: post, get: get, fetchHtml: fetchHtml, toast: toast, busy: busy, poll: poll };
})();

// Leads board on a phone: the stage chips slide the board sideways to that
// column instead of jumping the whole page.
document.addEventListener("click", function (e) {
  var link = e.target.closest(".kanban-jump a");
  if (!link) return;
  var col = document.querySelector(link.getAttribute("href"));
  if (!col) return;
  e.preventDefault();
  col.parentNode.scrollTo({ left: col.offsetLeft - 16, behavior: "smooth" });
});
