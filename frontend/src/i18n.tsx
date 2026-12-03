// Idioma de la interfaz: se detecta del navegador (español o inglés) y la persona puede cambiarlo; se recuerda.
// Los textos se escriben en español en el código y t() los traduce con el diccionario de locales/en.ts.
import { EN } from './locales/en';

export type Lang = 'es' | 'en';
const STORAGE_KEY = 'ajh-lang';

export function detectLang(): Lang {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored === 'es' || stored === 'en') return stored;
  return browserLang();
}

/** Idioma del navegador, ignorando la elección guardada. */
export function browserLang(): Lang {
  const preferred = navigator.languages?.length ? navigator.languages : [navigator.language];
  return preferred.some((code) => code?.toLowerCase().startsWith('es')) ? 'es' : 'en';
}

let current: Lang = detectLang();
document.documentElement.lang = current;

export function getLang(): Lang { return current; }
export function isLangStored(): boolean { return localStorage.getItem(STORAGE_KEY) !== null; }

export function setLang(lang: Lang | 'auto') {
  if (lang === 'auto') localStorage.removeItem(STORAGE_KEY); else localStorage.setItem(STORAGE_KEY, lang);
  current = detectLang();
  document.documentElement.lang = current;
}

/** Traduce un texto escrito en español; si falta en el diccionario se muestra en español. */
export function t(text: string): string {
  if (current === 'es' || !text) return text;
  return EN[text] ?? EN[text.trim()] ?? text;
}

/** Traduce un texto con marcadores {0}, {1}… y los reemplaza por los valores. */
export function tf(text: string, ...values: unknown[]): string {
  return t(text).replace(/\{(\d+)\}/g, (_, index) => String(values[Number(index)] ?? ''));
}

/** Objeto de etiquetas cuyos textos se traducen al leerlos (sigue el idioma activo). */
export function tr<T extends object>(labels: T): T {
  const translate = (value: unknown): unknown =>
    typeof value === 'string' ? t(value) : Array.isArray(value) ? value.map(translate) : value;
  return new Proxy(labels, { get: (target, key) => translate(Reflect.get(target, key)) }) as T;
}

/** Configuración regional para fechas y números. */
export function locale(): string { return current === 'es' ? 'es-CL' : 'en-US'; }
