(() => {
  const storageKey = "sspace-theme";
  let savedTheme = null;
  try {
    savedTheme = localStorage.getItem(storageKey);
  } catch (error) {
    console.warn("Theme preference could not be read.", error);
  }

  const systemPrefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const initialTheme = savedTheme === "light" || savedTheme === "dark"
    ? savedTheme
    : (systemPrefersDark ? "dark" : "light");

  document.documentElement.dataset.theme = initialTheme;
  document.documentElement.style.colorScheme = initialTheme;

  document.addEventListener("DOMContentLoaded", () => {
    const header = document.querySelector(".site-header");
    if (!header) return;

    const button = document.createElement("button");
    button.className = "theme-toggle";
    button.type = "button";
    button.addEventListener("click", () => {
      const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.classList.add("theme-transition");
      document.documentElement.dataset.theme = nextTheme;
      document.documentElement.style.colorScheme = nextTheme;
      button.textContent = nextTheme === "dark" ? "\u2600" : "\u263E";
      button.setAttribute("aria-label", nextTheme === "dark" ? "Switch to light mode" : "Switch to dark mode");
      button.title = nextTheme === "dark" ? "Switch to light mode" : "Switch to dark mode";
      button.setAttribute("aria-pressed", String(nextTheme === "dark"));
      window.setTimeout(() => document.documentElement.classList.remove("theme-transition"), 250);
      try {
        localStorage.setItem(storageKey, nextTheme);
      } catch (error) {
        console.warn("Theme preference could not be saved.", error);
      }
    });

    const dark = document.documentElement.dataset.theme === "dark";
    button.textContent = dark ? "\u2600" : "\u263E";
    button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    button.title = dark ? "Switch to light mode" : "Switch to dark mode";
    button.setAttribute("aria-pressed", String(dark));
    header.appendChild(button);
  });
})();
