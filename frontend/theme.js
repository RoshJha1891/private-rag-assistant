/**
 * Shared Theme Controller (Light / Dark Mode) - KnowledgeAI
 * - Checks localStorage ('kb_theme') first
 * - Falls back to OS preference via window.matchMedia('(prefers-color-scheme: dark)')
 * - Runs synchronously in <head> to prevent any flash of unstyled/wrong theme (FOUC)
 */
(function () {
  const STORAGE_KEY = 'kb_theme';
  const mediaQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function getSavedTheme() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === 'dark' || saved === 'light') return saved;
    } catch (_) {
      // Ignore storage access errors
    }
    return null;
  }

  function resolveInitialTheme() {
    const saved = getSavedTheme();
    if (saved) return saved;
    return mediaQuery && mediaQuery.matches ? 'dark' : 'light';
  }

  function updateToggleUI(theme) {
    const btn = document.getElementById('themeToggleBtn');
    if (!btn) return;
    const isDark = theme === 'dark';
    btn.setAttribute('aria-pressed', String(isDark));
    btn.setAttribute('aria-label', isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode');
    btn.setAttribute('title', isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode');

    const label = btn.querySelector('.theme-toggle-label');
    if (label) {
      label.textContent = isDark ? 'Light' : 'Dark';
    }

    const sunIcon = btn.querySelector('.icon-sun');
    const moonIcon = btn.querySelector('.icon-moon');
    if (sunIcon && moonIcon) {
      sunIcon.style.display = isDark ? 'block' : 'none';
      moonIcon.style.display = isDark ? 'none' : 'block';
    }
  }

  function applyTheme(theme, persist) {
    const resolved = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', resolved);
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, resolved);
      } catch (_) {
        // Ignore storage access errors
      }
    }
    updateToggleUI(resolved);
  }

  // Apply synchronously before first paint (zero FOUC)
  applyTheme(resolveInitialTheme(), false);

  // Follow OS preference changes automatically if the user has not overridden it
  if (mediaQuery) {
    const onSystemChange = (e) => {
      if (!getSavedTheme()) {
        applyTheme(e.matches ? 'dark' : 'light', false);
      }
    };
    if (typeof mediaQuery.addEventListener === 'function') {
      mediaQuery.addEventListener('change', onSystemChange);
    } else if (typeof mediaQuery.addListener === 'function') {
      mediaQuery.addListener(onSystemChange);
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    const current = document.documentElement.getAttribute('data-theme') || resolveInitialTheme();
    updateToggleUI(current);

    const btn = document.getElementById('themeToggleBtn');
    if (btn) {
      btn.addEventListener('click', () => {
        const active = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
        applyTheme(active === 'dark' ? 'light' : 'dark', true);
      });
    }
  });

  window.KnowledgeTheme = {
    get: () => document.documentElement.getAttribute('data-theme') || 'light',
    set: (theme) => applyTheme(theme, true),
    toggle: () => {
      const active = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      applyTheme(active === 'dark' ? 'light' : 'dark', true);
    }
  };
})();
