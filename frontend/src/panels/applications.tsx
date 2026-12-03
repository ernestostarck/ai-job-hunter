import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState } from '../ui';
import { Application, applicationStatusLabels, responseError, safeHref } from '../shared';
import { ApplicationHistory } from './mail';

export function ApplicationsPanel() {
  const [applications, setApplications] = React.useState<Application[]>([]);
  const [company, setCompany] = React.useState('');
  const [role, setRole] = React.useState('');
  const [jobUrl, setJobUrl] = React.useState('');
  const [historyFor, setHistoryFor] = React.useState<number | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');

  async function load() {
    const response = await fetch('/api/applications', { cache: 'no-store' });
    if (!response.ok) { setError(await responseError(response, 'No se pudieron cargar las postulaciones.')); return; }
    setApplications(await response.json());
  }
  React.useEffect(() => { load(); }, []);

  async function changeStatus(item: Application, status: string) {
    if (!window.confirm(tf('¿Cambiar «{0}» a «{1}»? Quedará en el historial.', item.role, applicationStatusLabels[status]))) return;
    setError('');
    const response = await fetch(`/api/applications/${item.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status }) });
    if (!response.ok) { setError(await responseError(response, 'No se pudo cambiar el estado.')); return; }
    await load();
  }

  async function addApplication(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const response = await fetch('/api/applications', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ company, role, job_url: jobUrl }) });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo guardar la postulación.'));
      setCompany(''); setRole(''); setJobUrl(''); await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo guardar la postulación.')); }
    finally { setBusy(false); }
  }

  const active = applications.filter((a) => !['rejected', 'withdrawn', 'offer_received'].includes(a.status)).length;
  const inProcess = applications.filter((a) => ['interview', 'technical_test', 'in_review'].includes(a.status)).length;
  return <>
    {error && <Alert tone="error" onClose={() => setError('')}>{error}</Alert>}
    <section className="stats">
      <article><small>{t('POSTULACIONES REGISTRADAS')}</small><strong>{applications.length}</strong></article>
      <article><small>{t('ACTIVAS')}</small><strong>{active}</strong></article>
      <article><small>{t('EN PROCESO')}</small><strong>{inProcess}</strong><span className="muted">{t('entrevista, prueba o revisión')}</span></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Actividad')}</h2><p className="muted">{t('Cada cambio de estado queda en el historial, junto con los correos que lo originaron.')}</p></div>
        <button className="button-secondary" onClick={load}>{t('Actualizar')}</button></div>
      {applications.length === 0 ? <EmptyState>{t('Todavía no hay postulaciones registradas.')}</EmptyState> : <div className="list">{applications.map((item) =>
        <article className="row application-row" key={item.id}>
          <div><b>{item.role}</b> <select className={`status-select app-${item.status}`} aria-label={t('Estado')} value={item.status} onChange={(e) => changeStatus(item, e.target.value)}>
            {Object.entries(applicationStatusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
            <p>{item.company}{item.submitted_at ? ` · ${new Date(item.submitted_at).toLocaleString(locale())}` : ''}</p>
            {historyFor === item.id && <ApplicationHistory applicationId={item.id} />}</div>
          <div className="row-actions">
            <button className="button-secondary button-small" onClick={() => setHistoryFor(historyFor === item.id ? null : item.id)}>{historyFor === item.id ? t('Ocultar historial') : t('Historial')}</button>
            {!item.job_url.includes('.invalid/') && <a href={safeHref(item.job_url)} target="_blank" rel="noreferrer">{t('Ver oferta ↗')}</a>}
          </div>
        </article>)}</div>}
    </section>
    <section className="panel">
      <h2>{t('Registrar una postulación hecha fuera del sistema')}</h2>
      <form onSubmit={addApplication} className="form-grid">
        <label>{t('Empresa')}<input required maxLength={200} value={company} onChange={(event) => setCompany(event.target.value)} /></label>
        <label>{t('Cargo')}<input required maxLength={200} value={role} onChange={(event) => setRole(event.target.value)} /></label>
        <label className="wide">{t('Enlace de la oferta')}<input required type="url" value={jobUrl} onChange={(event) => setJobUrl(event.target.value)} /></label>
        <button disabled={busy}>{busy ? t('Guardando…') : t('Guardar postulación')}</button>
      </form>
    </section>
  </>;
}
