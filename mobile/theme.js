(() => {
  const storageKey = "sspace-theme";
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function getPreference() {
    try {
      const saved = localStorage.getItem(storageKey);
      return saved === "light" || saved === "dark" || saved === "system" ? saved : "system";
    } catch (error) {
      return "system";
    }
  }

  function applyPreference(preference) {
    const theme = preference === "system"
      ? (media && media.matches ? "dark" : "light")
      : preference;
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
  }

  function setPreference(preference) {
    if (!["light", "dark", "system"].includes(preference)) return getPreference();
    try {
      localStorage.setItem(storageKey, preference);
    } catch (error) {
      console.warn("Theme preference could not be saved.", error);
    }
    applyPreference(preference);
    return preference;
  }

  window.getSspaceThemePreference = getPreference;
  window.setSspaceThemePreference = setPreference;
  applyPreference(getPreference());

  if (media) {
    const onSystemThemeChange = () => {
      if (getPreference() === "system") applyPreference("system");
    };
    if (media.addEventListener) media.addEventListener("change", onSystemThemeChange);
    else if (media.addListener) media.addListener(onSystemThemeChange);
  }

  document.addEventListener("DOMContentLoaded", () => {
    const header = document.querySelector(".site-header");
    if (!header) return;

    const button = document.createElement("button");
    button.className = "theme-toggle";
    button.type = "button";
    button.addEventListener("click", () => {
      const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.classList.add("theme-transition");
      setPreference(nextTheme);
      button.textContent = nextTheme === "dark" ? "\u2600" : "\u263E";
      button.setAttribute("aria-label", nextTheme === "dark" ? "Switch to light mode" : "Switch to dark mode");
      button.title = nextTheme === "dark" ? "Switch to light mode" : "Switch to dark mode";
      button.setAttribute("aria-pressed", String(nextTheme === "dark"));
      window.setTimeout(() => document.documentElement.classList.remove("theme-transition"), 250);
    });

    const dark = document.documentElement.dataset.theme === "dark";
    button.textContent = dark ? "\u2600" : "\u263E";
    button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    button.title = dark ? "Switch to light mode" : "Switch to dark mode";
    button.setAttribute("aria-pressed", String(dark));
    header.appendChild(button);
  });
})();
