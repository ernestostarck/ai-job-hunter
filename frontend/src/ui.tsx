// Componentes visuales básicos: íconos, avisos (banners), estados vacíos y encabezados.
import React from 'react';
import { t } from './i18n';

const PATHS: Record<string, string> = {
  dashboard: 'M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z',
  applications: 'M10 6V4h4v2M3 8h18v11H3zM3 13h18',
  offers: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3',
  packages: 'M22 12h-6l-2 3h-4l-2-3H2M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6z',
  submissions: 'M22 2 11 13M22 2l-7 20-4-9-9-4z',
  mail: 'M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM22 6l-10 7L2 6',
  autonomy: 'M12 2v4M12 18v4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M2 12h4M18 12h4M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8',
  security: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z',
  profile: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  moon: 'M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z',
  monitor: 'M3 4h18v12H3zM8 20h8M12 16v4',
  globe: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20',
  logout: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9',
  info: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM12 16v-4M12 8h.01',
  success: 'M22 11.1V12a10 10 0 1 1-5.9-9.1M22 4 12 14l-3-3',
  warning: 'M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01',
  error: 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM15 9l-6 6M9 9l6 6',
  close: 'M18 6 6 18M6 6l12 12',
  lock: 'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4',
  spark: 'M12 3l1.9 5.8L20 10l-6.1 1.2L12 17l-1.9-5.8L4 10l6.1-1.2z',
  code: 'M16 18l6-6-6-6M8 6l-6 6 6 6',
  chart: 'M3 3v18h18M7 16v-5M12 16V8M17 16v-8',
};

export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name] || PATHS.info} /></svg>;
}

export type Tone = 'info' | 'success' | 'warning' | 'error';

/** Aviso con ícono y color según el tipo. Los errores se anuncian a lectores de pantalla de inmediato. */
export function Alert({ tone = 'info', title, children, onClose }: { tone?: Tone; title?: string; children?: React.ReactNode; onClose?: () => void }) {
  if (!children && !title) return null;
  return <div className={`alert alert-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
    <span className="alert-icon"><Icon name={tone} size={18} /></span>
    <div className="alert-body">{title && <strong className="alert-title">{title}</strong>}{children && <div>{children}</div>}</div>
    {onClose && <button className="alert-close" onClick={onClose} aria-label={t('Cerrar aviso')}><Icon name="close" size={16} /></button>}
  </div>;
}

export function EmptyState({ children }: { children: React.ReactNode }) {
  return <div className="empty-state"><Icon name="spark" size={20} /><span>{children}</span></div>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return <div className="page-header"><div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>{actions && <div className="page-actions">{actions}</div>}</div>;
}

/** Selector segmentado (tema, idioma). */
export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: string; icon?: string }[]; onChange: (value: T) => void; label: string;
}) {
  return <div className="segmented" role="radiogroup" aria-label={label}>{options.map((option) =>
    <button key={option.value} role="radio" aria-checked={value === option.value} title={option.label}
      className={value === option.value ? 'active' : ''} onClick={() => onChange(option.value)}>
      {option.icon ? <Icon name={option.icon} size={16} /> : null}<span className={option.icon ? 'sr-only' : ''}>{option.label}</span>
    </button>)}</div>;
}
