// Apply the saved look before the first paint, even in a local HTTP webview.
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const choices = ["system", "light", "dark"];
  const key = "seeu:appearance";
  function apply(value) {
    root.dataset.theme = choices.includes(value) ? value : "system";
    const dark =
      root.dataset.theme === "system" ? system.matches : value === "dark";
    root.dataset.mode = dark ? "dark" : "light";
    root.style.colorScheme = root.dataset.mode;
    for (const button of document.querySelectorAll("[data-look]"))
      button.setAttribute(
        "aria-pressed",
        button.dataset.look === root.dataset.theme,
      );
    document.querySelector('meta[name="theme-color"]').content =
      getComputedStyle(root).getPropertyValue("--canvas").trim() ||
      (dark ? "#121212" : "#ffffff");
    window.dispatchEvent(new Event("seeu:theme"));
  }
  let value;
  try {
    value = localStorage.getItem(key);
  } catch {}
  apply(value);
  document.addEventListener("DOMContentLoaded", () =>
    apply(root.dataset.theme),
  );
  system.addEventListener("change", () => apply(root.dataset.theme));
  window.addEventListener("storage", (e) => {
    if (e.key === key) apply(e.newValue);
  });
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-look]");
    if (!button) return;
    apply(button.dataset.look);
    try {
      localStorage.setItem(key, root.dataset.theme);
    } catch {}
  });
})();
