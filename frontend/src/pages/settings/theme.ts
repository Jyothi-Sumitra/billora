export function applyAppearancePreferences(prefs?: {
  theme_mode?: string;
  accent_color?: string;
  table_density?: string;
}) {
  if (!prefs) return;
  const root = document.documentElement;
  if (prefs.theme_mode === 'dark') {
    root.dataset.theme = 'dark';
  } else {
    root.dataset.theme = 'light';
  }
  if (prefs.accent_color && /^#[0-9a-fA-F]{6}$/.test(prefs.accent_color)) {
    root.style.setProperty('--brand-accent', prefs.accent_color);
  }
  root.dataset.density = prefs.table_density === 'compact' ? 'compact' : 'comfortable';
}
