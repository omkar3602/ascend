// The light/dark toggle on Settings. Until it's used, every page follows the
// system. Once used, the choice is saved on this device ("ascend-theme" in
// localStorage) and every page applies it before drawing (core/macros.html).
(function () {
  const buttons = Array.from(document.querySelectorAll(".as-theme-toggle"));
  if (!buttons.length) return;
  const root = document.documentElement;
  const systemDark = window.matchMedia("(prefers-color-scheme: dark)");

  function current() {
    if (root.classList.contains("as-theme-dark")) return "dark";
    if (root.classList.contains("as-theme-light")) return "light";
    return systemDark.matches ? "dark" : "light";
  }

  function show() {
    const dark = current() === "dark";
    buttons.forEach((btn) => {
      btn.textContent = dark ? "☀︎" : "☾";
      btn.title = dark ? "Switch to light mode" : "Switch to dark mode";
      btn.setAttribute("aria-label", btn.title);
      btn.hidden = false;
    });
  }

  function set(theme) {
    root.classList.remove("as-theme-light", "as-theme-dark");
    root.classList.add("as-theme-" + theme);
    try { localStorage.setItem("ascend-theme", theme); } catch (e) {}
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
      m.setAttribute("content", theme === "dark" ? "#0F1217" : "#F7F6F2");
    });
    show();
  }

  buttons.forEach((btn) => btn.addEventListener("click", () => set(current() === "dark" ? "light" : "dark")));
  systemDark.addEventListener("change", show);
  show();
})();
