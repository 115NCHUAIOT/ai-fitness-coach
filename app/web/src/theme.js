// Set the palette before the first paint on both the coach and map pages.
(() => {
  const key = "pace.theme";
  function apply(dark) {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector('meta[name="theme-color"]').content = dark ? "#0a1f19" : "#f5fcf9";
    const option = document.getElementById("darkTheme");
    if (option) option.checked = dark;
  }
  function restore() {
    try {
      apply(localStorage.getItem(key) === "dark");
    } catch {
      apply(false);
    }
  }
  restore();
  window.addEventListener("pageshow", restore);
  window.addEventListener("storage", restore);
  document.addEventListener("DOMContentLoaded", () => {
    const option = document.getElementById("darkTheme");
    if (!option) return;
    option.checked = document.documentElement.dataset.theme === "dark";
    option.onchange = () => {
      apply(option.checked);
      try {
        localStorage.setItem(key, document.documentElement.dataset.theme);
      } catch {
        // The current page still supports switching when storage is unavailable.
      }
    };
  });
})();
