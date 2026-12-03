// Tema claro/oscuro: sigue al sistema operativo por defecto y la persona puede fijarlo; se recuerda.
export type ThemePreference = 'system' | 'light' | 'dark';
const STORAGE_KEY = 'ajh-theme';
const media = window.matchMedia('(prefers-color-scheme: dark)');

export function getThemePreference(): ThemePreference {
  const stored = localStorage.getItem(STORAGE_KEY);
  return stored === 'light' || stored === 'dark' ? stored : 'system';
}

export function resolvedTheme(preference = getThemePreference()): 'light' | 'dark' {
  return preference === 'system' ? (media.matches ? 'dark' : 'light') : preference;
}

export function applyTheme(preference = getThemePreference()) {
  if (preference === 'system') localStorage.removeItem(STORAGE_KEY); else localStorage.setItem(STORAGE_KEY, preference);
  const theme = resolvedTheme(preference);
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
}

/** Vuelve a aplicar el tema cuando el sistema cambia entre claro y oscuro (solo en modo «sistema»). */
export function watchSystemTheme(onChange: () => void): () => void {
  const listener = () => { if (getThemePreference() === 'system') { applyTheme('system'); onChange(); } };
  media.addEventListener('change', listener);
  return () => media.removeEventListener('change', listener);
}
