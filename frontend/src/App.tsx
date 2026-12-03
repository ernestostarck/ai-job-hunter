// Estructura del panel: inicio de sesión, navegación lateral, barra superior (tema e idioma) y secciones.
import React from 'react';
import { browserLang, getLang, Lang, setLang, t } from './i18n';
import { applyTheme, resolvedTheme, watchSystemTheme } from './theme';
import { Alert, Icon, PageHeader, Segmented } from './ui';
import { Section } from './shared';
import { ApplicationsPanel } from './panels/applications';
import { AutonomyPanel } from './panels/autonomy';
import { DashboardPanel } from './panels/dashboard';
import { GmailPanel } from './panels/mail';
import { OffersPanel } from './panels/offers';
import { PackagesPanel } from './panels/packages';
import { ProfilePanel } from './panels/profile';
import { SecurityPanel } from './panels/security';
import { SubmissionsPanel } from './panels/submissions';

type NavItem = { id: Section; label: string; icon: string; subtitle: string; badge?: string[] };
// Secciones principales del menú lateral.
const NAV: NavItem[] = [
  { id: 'dashboard', label: 'Resumen', icon: 'dashboard', subtitle: 'Indicadores, pendientes y estado del sistema.' },
  { id: 'offers', label: 'Ofertas', icon: 'offers', subtitle: 'Ofertas vigentes evaluadas según tu perfil verificado.' },
  { id: 'packages', label: 'Bandeja', icon: 'packages', subtitle: 'CV adaptado, carta y respuestas para revisar y aprobar.', badge: ['packages_draft'] },
  { id: 'submissions', label: 'Envíos', icon: 'submissions', subtitle: 'Cada envío con tu autorización y un comprobante verificable.', badge: ['submissions_uncertain', 'assisted_ready'] },
  { id: 'applications', label: 'Postulaciones', icon: 'applications', subtitle: 'Estado e historial de cada postulación.', badge: ['followups'] },
];
// «Perfil» agrupa la configuración personal en pestañas.
const PROFILE_TABS: NavItem[] = [
  { id: 'profile', label: 'Perfil y CV', icon: 'profile', subtitle: 'Tus CV, los datos extraídos y sus evidencias.' },
  { id: 'mail', label: 'Correo', icon: 'mail', subtitle: 'Respuestas de empresas detectadas en Gmail (solo lectura).', badge: ['email_alerts', 'email_pending'] },
  { id: 'autonomy', label: 'Autonomía', icon: 'autonomy', subtitle: 'Qué puede hacer el sistema sin ti y la parada de emergencia.', badge: ['policy_queue'] },
  { id: 'security', label: 'Seguridad', icon: 'security', subtitle: 'Respaldos, recuperación y privacidad de tus datos.' },
];
const PROFILE_GROUP: NavItem = { id: 'profile', label: 'Perfil', icon: 'profile', subtitle: '', badge: PROFILE_TABS.flatMap((tab) => tab.badge || []) };

// Muestran lo que está activo (al inicio, lo detectado en el sistema). Elegir lo mismo que el sistema vuelve a seguirlo.
function Preferences({ onTheme, onLang }: { onTheme: (v: 'light' | 'dark') => void; onLang: (v: Lang) => void }) {
  return <div className="preferences">
    <Segmented label={t('Tema')} value={resolvedTheme()} onChange={onTheme} options={[
      { value: 'light', label: t('Tema claro'), icon: 'sun' }, { value: 'dark', label: t('Tema oscuro'), icon: 'moon' }]} />
    <Segmented label={t('Idioma')} value={getLang()} onChange={onLang} options={[
      { value: 'es', label: 'ES' }, { value: 'en', label: 'EN' }]} />
  </div>;
}

export function App() {
  const [authenticated, setAuthenticated] = React.useState<boolean | null>(null);
  const [token, setToken] = React.useState('');
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  const [, setRevision] = React.useState(0);
  const [pending, setPending] = React.useState<Record<string, number>>({});
  const [section, setSection] = React.useState<Section>(() => {
    const result = new URLSearchParams(window.location.search).get('gmail');
    return result === 'connected' || result === 'denied' || result === 'error' ? 'mail' : 'dashboard';
  });

  React.useEffect(() => watchSystemTheme(() => setRevision((r) => r + 1)), []);
  React.useEffect(() => {
    if (new URLSearchParams(window.location.search).get('gmail') === 'send_connected') {
      setNotice(t('Envío del reporte autorizado (permiso de solo envío). Ya puedes usar «Enviar ahora» en el reporte diario.'));
      window.history.replaceState(null, '', window.location.pathname);
    }
    fetch('/api/auth/session', { cache: 'no-store' })
      .then(async (response) => { if (!response.ok) throw new Error(); setAuthenticated((await response.json()).authenticated); })
      .catch(() => { setError(t('No se pudo comprobar la sesión local.')); setAuthenticated(false); });
  }, []);

  async function loadPending() {
    const response = await fetch('/api/metrics', { cache: 'no-store' });
    if (response.status === 401) { setAuthenticated(false); return; }
    if (response.ok) setPending((await response.json()).pending || {});
  }
  React.useEffect(() => {
    if (!authenticated) return;
    loadPending();
    const timer = window.setInterval(loadPending, 60000);
    return () => window.clearInterval(timer);
  }, [authenticated, section]);

  React.useEffect(() => {
    document.querySelectorAll('.nav-item.active, .subnav-item.active').forEach((el) => el.scrollIntoView({ block: 'nearest', inline: 'center' }));
  }, [section, authenticated]);

  function changeTheme(value: 'light' | 'dark') {
    applyTheme(value === resolvedTheme('system') ? 'system' : value); setRevision((r) => r + 1);
  }
  function changeLang(value: Lang) { setLang(value === browserLang() ? 'auto' : value); setRevision((r) => r + 1); }

  async function login(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError('');
    const response = await fetch('/api/auth/session', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) });
    if (!response.ok) { setError(response.status === 401 ? t('El token no es correcto.') : response.status === 429 ? t('Demasiados intentos. Espera unos minutos.') : t('No se pudo iniciar sesión.')); return; }
    setToken(''); setAuthenticated(true);
  }
  async function logout() { await fetch('/api/auth/session', { method: 'DELETE' }); setAuthenticated(false); }

  const preferences = <Preferences onTheme={changeTheme} onLang={changeLang} />;
  if (!authenticated) return <main className="login-shell">
    <div className="login-top">{preferences}</div>
    <section className="login-card">
      <div className="brand"><span className="brand-mark"><Icon name="spark" size={20} /></span><div><b>AI Job Hunter</b><small>{t('Local · privado')}</small></div></div>
      {authenticated === null ? <><h1>{t('Comprobando acceso')}</h1><p className="muted">{t('Conectando con el backend local…')}</p></> : <>
        <h1>{t('Inicia sesión')}</h1>
        <p className="muted">{t('Usa el token local. Se intercambia por una sesión protegida y no se guarda en el navegador.')}</p>
        <form className="login-form" onSubmit={login}>
          <label htmlFor="api-token">{t('Token de acceso local')}</label>
          <input id="api-token" type="password" autoComplete="current-password" required minLength={32} value={token} onChange={(event) => setToken(event.target.value)} />
          {error && <Alert tone="error">{error}</Alert>}
          <button><Icon name="lock" size={16} />{t('Entrar al panel')}</button>
        </form>
        <p className="login-foot">{t('Tus datos y documentos se procesan solo en este equipo.')}</p>
      </>}
    </section>
  </main>;

  const inProfile = PROFILE_TABS.some((tab) => tab.id === section);
  const current = [...NAV, ...PROFILE_TABS].find((item) => item.id === section)!;
  const badge = (item: NavItem) => (item.badge || []).reduce((sum, key) => sum + (pending[key] || 0), 0);
  const counter = (count: number) => count > 0 && <span className="nav-badge" aria-label={`${count} ${t('pendientes')}`}>{count > 99 ? '99+' : count}</span>;
  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><Icon name="spark" size={20} /></span><div><b>AI Job Hunter</b><small>{t('Local · privado')}</small></div></div>
      <nav className="nav" aria-label={t('Secciones')}>{[...NAV, PROFILE_GROUP].map((item) => {
        const active = item === PROFILE_GROUP ? inProfile : section === item.id;
        return <button key={item.label} className={active ? 'nav-item active' : 'nav-item'} aria-current={active ? 'page' : undefined}
          onClick={() => setSection(item === PROFILE_GROUP && inProfile ? section : item.id)}>
          <Icon name={item.icon} /><span>{t(item.label)}</span>{counter(badge(item))}
        </button>;
      })}</nav>
      <div className="sidebar-foot"><button className="nav-item" onClick={logout}><Icon name="logout" /><span>{t('Cerrar sesión')}</span></button></div>
    </aside>
    <div className="main-area">
      <header className="topbar">
        <PageHeader title={t(inProfile ? 'Perfil' : current.label)} subtitle={t(current.subtitle)} />
        {preferences}
      </header>
      <main className="content">
        {inProfile && <nav className="subnav" aria-label={t('Perfil')}>{PROFILE_TABS.map((tab) =>
          <button key={tab.id} className={section === tab.id ? 'subnav-item active' : 'subnav-item'} aria-current={section === tab.id ? 'page' : undefined} onClick={() => setSection(tab.id)}>
            <Icon name={tab.icon} size={16} /><span>{t(tab.label)}</span>{counter(badge(tab))}
          </button>)}</nav>}
        {error && <Alert tone="error" onClose={() => setError('')}>{error}</Alert>}
        {notice && <Alert tone="success" onClose={() => setNotice('')}>{notice}</Alert>}
        {section === 'dashboard' && <DashboardPanel go={setSection} />}
        {section === 'applications' && <ApplicationsPanel />}
        {section === 'offers' && <OffersPanel />}
        {section === 'packages' && <PackagesPanel />}
        {section === 'submissions' && <SubmissionsPanel />}
        {section === 'mail' && <GmailPanel />}
        {section === 'autonomy' && <AutonomyPanel />}
        {section === 'security' && <SecurityPanel />}
        {section === 'profile' && <ProfilePanel />}
      </main>
      <footer className="footer">{t('La aplicación y los documentos se procesan localmente.')}</footer>
    </div>
  </div>;
}
