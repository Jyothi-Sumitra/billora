export function applyAppearancePreferences(prefs?: {
  theme_mode?: string;
}) {
  if (!prefs) return;
  document.documentElement.dataset.theme = prefs.theme_mode === 'dark' ? 'dark' : 'light';
}
