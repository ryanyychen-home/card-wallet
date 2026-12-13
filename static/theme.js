// Apply before styles load so the saved/system appearance is used on first paint.
(() => {
  const storageKey = 'card-wallet-appearance';
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const valid = new Set(['system', 'light', 'dark']);
  let preference = 'system';
  try {
    const saved = localStorage.getItem(storageKey);
    if (valid.has(saved)) preference = saved;
  } catch {
    // System matching remains available when browser storage is disabled.
  }

  function apply() {
    document.documentElement.dataset.appearance = preference;
    document.documentElement.dataset.theme =
      preference === 'system' ? (system.matches ? 'dark' : 'light') : preference;
    document.querySelectorAll('[data-theme-choice]').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.themeChoice === preference));
    });
  }

  apply();
  document.addEventListener('DOMContentLoaded', apply);
  system.addEventListener('change', apply);
  window.addEventListener('storage', (event) => {
    if (event.key !== storageKey && event.key !== null) return;
    preference = valid.has(event.newValue) ? event.newValue : 'system';
    apply();
  });
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-theme-choice]');
    if (!button) return;
    preference = valid.has(button.dataset.themeChoice) ? button.dataset.themeChoice : 'system';
    try {
      localStorage.setItem(storageKey, preference);
    } catch {
      // Keep the selected appearance active for this page even without storage.
    }
    apply();
  });
})();
