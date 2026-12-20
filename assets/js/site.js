(function () {
  "use strict";

  // 1. Theme toggle with safe storage fallback
  const root = document.documentElement;
  const themeBtn = document.getElementById("theme-toggle");

  function getStoredTheme() {
    try {
      return window.localStorage.getItem("titaniumos-theme");
    } catch (_) {
      return null;
    }
  }

  function storeTheme(theme) {
    try {
      window.localStorage.setItem("titaniumos-theme", theme);
    } catch (_) {
      // Ignore storage errors under strict browser policies
    }
  }

  function effectiveTheme() {
    const explicit = root.getAttribute("data-theme");
    if (explicit === "dark" || explicit === "light") {
      return explicit;
    }
    return window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function syncThemeButton() {
    if (!themeBtn) {
      return;
    }
    const current = effectiveTheme();
    const next = current === "dark" ? "light" : "dark";
    // The visible text names the action, so it is the accessible name too. No aria-pressed:
    // a button whose label changes with state must not also report a pressed state.
    themeBtn.textContent = next === "dark" ? "Dark theme" : "Light theme";
    themeBtn.setAttribute("title", "Switch to " + next + " theme");
    themeBtn.removeAttribute("aria-label");
    themeBtn.removeAttribute("aria-pressed");
  }

  // theme-init.js already applied the saved theme before first paint; this is a fallback.
  const savedTheme = getStoredTheme();
  if (savedTheme === "dark" || savedTheme === "light") {
    root.setAttribute("data-theme", savedTheme);
  }
  syncThemeButton();

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      storeTheme(next);
      syncThemeButton();
    });
  }

  // 2. Mobile navigation drawer
  const navToggle = document.getElementById("nav-toggle");
  const primaryNav = document.getElementById("primary-nav");

  if (navToggle && primaryNav) {
    navToggle.addEventListener("click", function () {
      const isOpen = primaryNav.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(isOpen));
    });

    // Close the mobile drawer once a link in it is chosen.
    primaryNav.addEventListener("click", function (event) {
      if (event.target.closest("a") && primaryNav.classList.contains("is-open")) {
        primaryNav.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && primaryNav.classList.contains("is-open")) {
        primaryNav.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
        navToggle.focus();
      }
    });
  }

  // 3. Accessible tabbed interfaces (Architecture pillars + Offutt protocol viewer)
  const tabContainers = document.querySelectorAll("[data-tabs]");
  tabContainers.forEach(function (container) {
    const tabs = Array.from(container.querySelectorAll('[role="tab"]'));
    const panels = Array.from(container.querySelectorAll('[role="tabpanel"]'));

    function activateTab(tab) {
      const targetId = tab.getAttribute("aria-controls");
      tabs.forEach(function (t) {
        const active = t === tab;
        t.setAttribute("aria-selected", String(active));
        t.setAttribute("tabindex", active ? "0" : "-1");
      });
      panels.forEach(function (panel) {
        panel.hidden = panel.id !== targetId;
      });
    }

    tabs.forEach(function (tab, index) {
      tab.addEventListener("click", function () {
        activateTab(tab);
      });

      tab.addEventListener("keydown", function (event) {
        let nextIndex = null;
        if (event.key === "ArrowRight") {
          nextIndex = (index + 1) % tabs.length;
        } else if (event.key === "ArrowLeft") {
          nextIndex = (index - 1 + tabs.length) % tabs.length;
        } else if (event.key === "Home") {
          nextIndex = 0;
        } else if (event.key === "End") {
          nextIndex = tabs.length - 1;
        }
        if (nextIndex !== null) {
          event.preventDefault();
          activateTab(tabs[nextIndex]);
          tabs[nextIndex].focus();
        }
      });
    });
  });

  // 4. Copy-to-clipboard buttons for code blocks
  const liveRegion = document.getElementById("copy-status");
  const copyButtons = document.querySelectorAll(".copy-btn");

  copyButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      const targetId = btn.getAttribute("data-copy-target");
      const block = targetId
        ? document.getElementById(targetId)
        : btn.closest(".code-block") &&
          btn.closest(".code-block").querySelector("code");
      if (!block) {
        return;
      }

      const text = block.textContent || "";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard
          .writeText(text)
          .then(function () {
            announceCopied(btn);
          })
          .catch(function () {
            fallbackCopy(text, btn);
          });
      } else {
        fallbackCopy(text, btn);
      }
    });
  });

  const copyTimers = new WeakMap();

  function fallbackCopy(text, btn) {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.className = "sr-only";
    document.body.appendChild(textarea);
    textarea.select();
    let copied = false;
    try {
      copied = Boolean(document.execCommand("copy"));
    } catch (_) {
      copied = false;
    }
    document.body.removeChild(textarea);
    if (copied) {
      announceCopied(btn);
    } else {
      announceCopyFailed(btn);
    }
  }

  function setCopyStatus(btn, label, announcement) {
    const original = btn.getAttribute("data-label") || "Copy";
    const prevTimer = copyTimers.get(btn);
    if (prevTimer) {
      window.clearTimeout(prevTimer);
    }
    btn.textContent = label;
    if (liveRegion) {
      liveRegion.textContent = announcement;
    }
    const timerId = window.setTimeout(function () {
      btn.textContent = original;
      copyTimers.delete(btn);
    }, 1800);
    copyTimers.set(btn, timerId);
  }

  function announceCopied(btn) {
    setCopyStatus(btn, "Copied", "Command copied to clipboard.");
  }

  function announceCopyFailed(btn) {
    setCopyStatus(btn, "Copy failed", "Failed to copy command to clipboard.");
  }
})();
