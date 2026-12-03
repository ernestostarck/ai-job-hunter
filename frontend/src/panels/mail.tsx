import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert } from '../ui';
import { Application, responseError, GmailStatus, MailItem, ApplicationEventView, applicationStatusLabels, suggestedStatus,
  SyncRun, QueueItem, Page, runStatusLabels } from '../shared';

const PAGE = 50;
const when = (value: string | null) => value ? new Date(value).toLocaleString(locale()) : '—';

async function send(path: string, method: string, body?: object): Promise<{ ok: boolean; error?: string; data?: unknown }> {
  const response = await fetch(path, { method, headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined });
  if (!response.ok) return { ok: false, error: await responseError(response, 'No se pudo guardar.') };
  return { ok: true, data: await response.json() };
}

export function MailCard({ item, applications, onReviewed }: { item: MailItem; applications: Application[]; onReviewed: () => void }) {
  const [target, setTarget] = React.useState<number | ''>('');
  const [apply, setApply] = React.useState(true);
  const [open, setOpen] = React.useState(false);
  const [changing, setChanging] = React.useState(false);
  const [error, setError] = React.useState('');
  async function review(body: object) {
    setError('');
    const result = await send(`/api/gmail/messages/${item.id}`, 'PATCH', body);
    if (!result.ok) { setError(result.error || ''); return; }
    setChanging(false); onReviewed();
  }
  async function unlink() {
    if (!window.confirm(t('El correo volverá a «Por revisar». El estado de la postulación no cambia. ¿Continuar?'))) return;
    review({ action: 'unlink' });
  }
  const suggestion = suggestedStatus[item.category];
  const linkedTo = applications.find((a) => a.id === item.application_id);
  const linkForm = (label: string, others: Application[]) => <div className="row-actions mail-review">
    <label className="sr-only" htmlFor={`link-${item.id}`}>{t('Postulación')}</label>
    <select id={`link-${item.id}`} value={target} onChange={(e) => setTarget(e.target.value ? Number(e.target.value) : '')}>
      <option value="">{t('Vincular con…')}</option>
      {others.map((a) => <option key={a.id} value={a.id}>{a.role} · {a.company}</option>)}
    </select>
    {suggestion && <label className="check-label"><input type="checkbox" checked={apply} onChange={(e) => setApply(e.target.checked)} />{t('Cambiar estado a «')}{applicationStatusLabels[suggestion]}»</label>}
    <button disabled={!target} onClick={() => review({ action: 'link', application_id: target, apply_status: apply && !!suggestion })}>{t(label)}</button>
  </div>;
  return <article className="mail-card">
    <div className="offer-head">
      <div><h3>{item.subject || t('(sin asunto)')}</h3><p className="muted">{item.from_name || item.from_address} · {item.from_address} · {when(item.received_at)}</p></div>
      <div className="offer-side"><span className={`tag mail-${item.category}`}>{item.category_label}</span></div>
    </div>
    {item.action && <p className={item.needs_action || item.state === 'pending' ? 'eval-line eval-pending' : 'eval-line package-ok'}>{item.needs_action || item.state === 'pending' ? '!' : '✓'} {item.action}</p>}
    {item.state === 'linked' && linkedTo && <p className="muted">{t('Vinculado a:')} <b>{linkedTo.role} · {linkedTo.company}</b></p>}
    {item.match_reasons.length > 0 && <p className="muted">{t('Coincidencias:')}{' '}{item.match_reasons.join(' · ')}</p>}
    <button className="button-secondary button-small" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? t('Ocultar correo') : t('Ver extracto')}</button>
    {open && <pre className="mail-excerpt">{item.excerpt}</pre>}
    {item.state === 'pending' && <>
      {linkForm('Vincular', applications)}
      <div className="row-actions"><button className="button-secondary" onClick={() => review({ action: 'dismiss' })}>{t('No es de una postulación')}</button></div>
    </>}
    {item.state === 'linked' && <div className="row-actions">
      <button className="button-secondary button-small" onClick={() => setChanging(!changing)} aria-expanded={changing}>{t('Cambiar postulación')}</button>
      <button className="button-secondary button-small" onClick={unlink}>{t('Desvincular')}</button>
    </div>}
    {item.state === 'linked' && changing && linkForm('Cambiar', applications.filter((a) => a.id !== item.application_id))}
    {item.state !== 'pending' && item.needs_action && !item.reviewed_at && <button className="button-secondary button-small" onClick={() => review({ action: 'acknowledge' })}>{t('Marcar como atendida')}</button>}
    {error && <Alert tone="error">{error}</Alert>}
  </article>;
}

type ReviewView = 'pending' | 'conflicts' | 'alerts' | 'linked' | 'dismissed';

function ReviewSection({ applications, status, onChanged }: { applications: Application[]; status: GmailStatus | null; onChanged: () => void }) {
  const [view, setView] = React.useState<ReviewView>('pending');
  const [items, setItems] = React.useState<MailItem[]>([]);
  const [more, setMore] = React.useState(false);
  async function load(offset = 0) {
    const response = await fetch(`/api/gmail/messages?state=${view}&limit=${PAGE}&offset=${offset}`, { cache: 'no-store' });
    if (!response.ok) return;
    const page: MailItem[] = await response.json();
    setItems((current) => offset ? [...current, ...page] : page);
    setMore(page.length === PAGE);
  }
  React.useEffect(() => { load(); }, [view]);
  const counts = status?.counts || {};
  const tabs: [ReviewView, string, number | undefined][] = [['pending', 'Por revisar', counts.pending], ['conflicts', 'Conflictos', status?.conflicts],
    ['alerts', 'Alertas', status?.alerts], ['linked', 'Vinculados', undefined], ['dismissed', 'Descartados', undefined]];
  return <>
    <nav className="tabs sub-tabs" aria-label={t('Revisión de correos')}>{tabs.map(([value, label, count]) =>
      <button key={value} className={view === value ? 'tab active' : 'tab'} aria-pressed={view === value} onClick={() => setView(value)}>
        {t(label)}{count ? <span className="tab-count">{count}</span> : null}</button>)}</nav>
    {view === 'conflicts' && <p className="muted">{t('Correos de un hilo que ya tiene un vínculo, pero que no lo heredaron porque el hilo apunta a varias postulaciones o la evidencia apunta a otra. Decide tú a cuál pertenecen.')}</p>}
    {items.length === 0 ? <p className="empty-state">{t('No hay correos en esta vista.')}</p>
      : items.map((item) => <MailCard key={item.id} item={item} applications={applications} onReviewed={() => { load(); onChanged(); }} />)}
    {more && <button className="button-secondary load-more" onClick={() => load(items.length)}>{t('Cargar más')}</button>}
  </>;
}

function QueueRow({ item, onChanged }: { item: QueueItem; onChanged: (message: string) => void }) {
  const [confirming, setConfirming] = React.useState(false);
  const [reason, setReason] = React.useState('');
  const [error, setError] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  async function act(action: 'retry' | 'dismiss') {
    setBusy(true); setError('');
    const result = await send(`/api/gmail/queue/${item.id}/${action}`, 'POST', action === 'dismiss' ? { reason: reason.trim() || null } : undefined);
    setBusy(false);
    if (!result.ok) { setError(result.error || ''); return; }
    onChanged(action === 'retry' ? t('Reintento programado: la próxima sincronización lo procesará.') : t('Correo descartado: no se volverá a descargar.'));
  }
  return <article className="queue-row">
    <div className="queue-main">
      <code className="queue-id" title={t('Identificador de Gmail')}>{item.gmail_id}</code>
      <span className="muted">{tf('{0} intentos', item.attempts)}</span>
      {item.last_error && <span className="queue-error">{item.last_error}</span>}
    </div>
    <dl className="queue-meta">
      <div><dt>{t('Último intento')}</dt><dd>{when(item.last_attempt_at)}</dd></div>
      {item.state === 'pending' && <div><dt>{t('Próximo intento')}</dt><dd>{item.next_attempt_at ? when(item.next_attempt_at) : t('en la próxima sincronización')}</dd></div>}
      {item.state === 'dismissed' && <div><dt>{t('Descartado')}</dt><dd>{when(item.dismissed_at)}{item.note ? ` · ${item.note}` : ''}</dd></div>}
    </dl>
    {item.state !== 'dismissed' && !confirming && <div className="row-actions">
      {item.state === 'failed' && <button className="button-small" disabled={busy} onClick={() => act('retry')}>{t('Reintentar')}</button>}
      <button className="button-secondary button-small" disabled={busy} onClick={() => setConfirming(true)}>{t('Descartar')}</button>
    </div>}
    {confirming && <div className="queue-confirm" role="group" aria-label={t('Confirmar descarte')}>
      <p>{t('El correo quedará descartado: no se volverá a descargar ni a encolar. La acción queda registrada.')}</p>
      <label>{t('Motivo (opcional)')}<input maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <div className="row-actions">
        <button className="button-danger button-small" disabled={busy} onClick={() => act('dismiss')}>{t('Confirmar descarte')}</button>
        <button className="button-secondary button-small" disabled={busy} onClick={() => { setConfirming(false); setReason(''); }}>{t('Cancelar')}</button>
      </div>
    </div>}
    {error && <Alert tone="error">{error}</Alert>}
  </article>;
}

function QueueSection({ status, onChanged }: { status: GmailStatus | null; onChanged: () => void }) {
  const [state, setState] = React.useState<'pending' | 'failed' | 'dismissed'>('failed');
  const [page, setPage] = React.useState<Page<QueueItem> | null>(null);
  const [notice, setNotice] = React.useState('');
  async function load(offset = 0) {
    const response = await fetch(`/api/gmail/queue?state=${state}&limit=${PAGE}&offset=${offset}`, { cache: 'no-store' });
    if (!response.ok) return;
    const next: Page<QueueItem> = await response.json();
    setPage((current) => offset && current ? { ...next, items: [...current.items, ...next.items] } : next);
  }
  React.useEffect(() => { load(); }, [state]);
  const queue = status?.queue;
  const filters: ['pending' | 'failed' | 'dismissed', string, number | undefined][] = [['pending', 'Pendientes', queue?.pending], ['failed', 'Fallidos', queue?.failed], ['dismissed', 'Descartados', queue?.dismissed]];
  return <>
    <p className="muted">{t('Cada correo encontrado en Gmail pasa por esta cola hasta procesarse. La cola solo guarda el identificador, los intentos y el tipo del último error; nunca el contenido.')}</p>
    <nav className="tabs sub-tabs" aria-label={t('Cola de sincronización')}>{filters.map(([value, label, count]) =>
      <button key={value} className={state === value ? 'tab active' : 'tab'} aria-pressed={state === value} onClick={() => { setState(value); setNotice(''); }}>
        {t(label)}{count ? <span className="tab-count">{count}</span> : null}</button>)}</nav>
    {notice && <Alert tone="success" onClose={() => setNotice('')}>{notice}</Alert>}
    {!page ? <p className="muted">{t('Cargando…')}</p> : page.items.length === 0 ? <p className="empty-state">{t('No hay correos en esta vista.')}</p>
      : <div className="queue-list">{page.items.map((item) => <QueueRow key={item.id} item={item} onChanged={(message) => { setNotice(message); load(); onChanged(); }} />)}</div>}
    {page && page.items.length < page.total && <button className="button-secondary load-more" onClick={() => load(page.items.length)}>{tf('Cargar más ({0} de {1})', page.items.length, page.total)}</button>}
  </>;
}

const runTone: Record<string, string> = { ok: 'health-ok', partial: 'run-warn', reauthorize: 'run-warn', running: 'run-info', error: 'health-bad', interrupted: 'health-bad' };

function duration(seconds: number | null) {
  if (seconds === null) return '—';
  return seconds < 60 ? tf('{0} s', Math.round(seconds)) : tf('{0} min', Math.round(seconds / 60));
}

function HistorySection() {
  const [page, setPage] = React.useState<Page<SyncRun> | null>(null);
  async function load(offset = 0) {
    const response = await fetch(`/api/gmail/runs?limit=${PAGE}&offset=${offset}`, { cache: 'no-store' });
    if (!response.ok) return;
    const next: Page<SyncRun> = await response.json();
    setPage((current) => offset && current ? { ...next, items: [...current.items, ...next.items] } : next);
  }
  React.useEffect(() => { load(); }, []);
  if (!page) return <p className="muted">{t('Cargando…')}</p>;
  if (page.items.length === 0) return <p className="empty-state">{t('Aún no hay sincronizaciones registradas.')}</p>;
  return <>
    <div className="table-scroll"><table className="data-grid runs-table">
      <caption className="sr-only">{t('Historial de sincronizaciones')}</caption>
      <thead><tr><th>{t('Inicio')}</th><th>{t('Estado')}</th><th>{t('Duración')}</th><th>{t('Listados')}</th><th>{t('Procesados')}</th>
        <th>{t('Vinculados')}</th><th>{t('Por revisar')}</th><th>{t('Errores')}</th><th>{t('En cola')}</th><th>{t('Fallidos')}</th><th>{t('Causa')}</th></tr></thead>
      <tbody>{page.items.map((run) => <tr key={run.id}>
        <td>{when(run.started_at)}</td>
        <td><span className={`tag ${runTone[run.status] || ''}`}>{runStatusLabels[run.status] || run.status}</span></td>
        <td>{duration(run.duration_seconds)}</td><td>{run.listed}</td><td>{run.processed}</td><td>{run.linked}</td><td>{run.pending}</td>
        <td>{run.errors}</td><td>{run.backlog}</td><td>{run.failed}</td>
        <td className="run-reason">{run.reason ? t(run.reason) : '—'}</td>
      </tr>)}</tbody></table></div>
    {page.items.length < page.total && <button className="button-secondary load-more" onClick={() => load(page.items.length)}>{tf('Cargar más ({0} de {1})', page.items.length, page.total)}</button>}
  </>;
}

export function GmailPanel() {
  const [applications, setApplications] = React.useState<Application[]>([]);
  React.useEffect(() => { fetch('/api/applications?limit=200', { cache: 'no-store' }).then((r) => r.ok ? r.json() : []).then(setApplications); }, []);
  const [status, setStatus] = React.useState<GmailStatus | null>(null);
  const [section, setSection] = React.useState<'review' | 'queue' | 'history'>('review');
  const [busy, setBusy] = React.useState(false);
  const [notice, setNotice] = React.useState('');
  const [error, setError] = React.useState('');
  const [revision, setRevision] = React.useState(0);
  async function loadStatus() {
    const s = await fetch('/api/gmail/status', { cache: 'no-store' });
    if (s.ok) setStatus(await s.json()); else setError(await responseError(s, 'No se pudo leer el estado de Gmail.'));
  }
  React.useEffect(() => { loadStatus(); }, []);
  React.useEffect(() => {
    const result = new URLSearchParams(window.location.search).get('gmail');
    if (result) {
      setNotice(result === 'connected' ? t('Gmail conectado con permiso de solo lectura. La primera sincronización revisa los últimos días.')
        : result === 'send_connected' ? t('Envío del reporte autorizado (permiso de solo envío). Ve a Resumen › Reporte diario › Enviar ahora.') : '');
      setError(result === 'denied' ? t('No se concedió el acceso a Gmail.') : result === 'error' ? t('Google no completó la autorización. Revisa el cliente OAuth y vuelve a intentarlo.') : '');
      window.history.replaceState(null, '', window.location.pathname);
    }
  }, []);
  async function post(path: string, fallback: string) {
    setBusy(true); setError('');
    try {
      const response = await fetch(path, { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, fallback));
      return await response.json();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t(fallback)); return null; }
    finally { setBusy(false); }
  }
  async function connect() {
    const data = await post('/api/gmail/connect', 'No se pudo iniciar la conexión.');
    if (data?.authorization_url?.startsWith('https://accounts.google.com/')) window.location.assign(data.authorization_url);
  }
  async function syncNow() {
    const data = await post('/api/gmail/sync', 'No se pudo sincronizar.');
    if (data) { setNotice(tf('Sincronizado: {0} correos nuevos · {1} vinculados · {2} por revisar.', data.new ?? 0, data.linked ?? 0, data.pending ?? 0)); refresh(); }
  }
  async function disconnect() {
    if (!window.confirm(t('Se revocará el acceso en Google y se borrará el token local. Los correos ya procesados se conservan. ¿Continuar?'))) return;
    if (await post('/api/gmail/disconnect', 'No se pudo desconectar.')) refresh();
  }
  function refresh() { loadStatus(); setRevision((r) => r + 1); }
  const counts = status?.counts || {};
  const last = status?.last_run;
  return <>
    <section className="stats">
      <article><small>{t('GMAIL')}</small><strong>{status?.status === 'connected' ? t('Conectado') : status?.status === 'reauthorize' ? t('Reconectar') : t('Sin conectar')}</strong></article>
      <article><small>{t('POR REVISAR')}</small><strong>{counts.pending ?? 0}</strong><span className="muted">{tf('{0} alertas · {1} conflictos', status?.alerts ?? 0, status?.conflicts ?? 0)}</span></article>
      <article><small>{t('COLA')}</small><strong>{status?.queue?.pending ?? 0}</strong><span className="muted">{tf('{0} fallidos', status?.queue?.failed ?? 0)}</span></article>
      <article><small>{t('ÚLTIMA PASADA')}</small><strong>{last ? runStatusLabels[last.status] || last.status : '—'}</strong><span className="muted">{last ? when(last.started_at) : t('sin registros')}</span></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Correo de postulaciones')}</h2>
        <p className="muted">{t('Lectura de Gmail con permiso de solo lectura cada')}{' '}{status?.poll_minutes ?? 5} minutos. Un correo solo cambia el estado de una postulación cuando se identifica con certeza la empresa y el cargo; si no, queda aquí para que lo revises. De los correos ajenos a postulaciones solo se guarda el identificador.</p></div>
        <div className="row-actions">
          {status?.status === 'connected' && <button className="button-secondary" disabled={busy} onClick={syncNow}>{busy ? t('Sincronizando…') : t('Sincronizar ahora')}</button>}
          {status?.configured && status.status !== 'connected' && <button disabled={busy} onClick={connect}>{status.status === 'reauthorize' ? t('Reconectar Gmail') : t('Conectar Gmail')}</button>}
          {status?.status !== 'disconnected' && <button className="button-danger" disabled={busy} onClick={disconnect}>{t('Desconectar')}</button>}
        </div></div>
      {notice && <Alert tone="info" onClose={() => setNotice('')}>{notice}</Alert>}
      {error && <Alert tone="error" onClose={() => setError('')}>{error}</Alert>}
      {status && !status.configured && <Alert tone="warning" title={t('Falta configurar el cliente OAuth.')}>
        <p>{t('En Google Cloud: habilita la Gmail API, crea un cliente OAuth de tipo')} <i>{t('Aplicación web')}</i> {t('con el URI de redirección')} <code>{status.redirect_uri}</code>{t(', descarga el JSON y guárdalo como')} <code>secrets/gmail_client.json</code>{t('. Luego reinicia la API.')}</p>
      </Alert>}
      {status?.status === 'connected' && <p className="muted">{t('Cuenta:')} <b>{status.email_address}</b> {t('· última sincronización')}{' '}{status.last_sync_at ? when(status.last_sync_at) : '—'}{status.last_sync_status && status.last_sync_status !== 'ok' ? ` (${runStatusLabels[status.last_sync_status] || status.last_sync_status})` : ''} · {status.messages_seen}{' '}{t('correos revisados')}</p>}
      {status?.status === 'connected' && status.last_sync_status === 'error' && <Alert tone="error" title={t('La última sincronización falló.')}>{status.last_error ? t(status.last_error) : ''}</Alert>}
      {status?.status === 'reauthorize' && <Alert tone="warning">{t('Google dejó de aceptar la autorización (')}{status.last_error || t('token vencido o revocado')}). Pulsa «Reconectar Gmail».</Alert>}
      <nav className="tabs mail-sections" aria-label={t('Secciones de correo')}>{([['review', 'Revisión'], ['queue', 'Cola de sincronización'], ['history', 'Historial']] as const).map(([value, label]) =>
        <button key={value} className={section === value ? 'tab active' : 'tab'} aria-pressed={section === value} onClick={() => setSection(value)}>{t(label)}</button>)}</nav>
      {section === 'review' && <ReviewSection key={`r${revision}`} applications={applications} status={status} onChanged={loadStatus} />}
      {section === 'queue' && <QueueSection key={`q${revision}`} status={status} onChanged={loadStatus} />}
      {section === 'history' && <HistorySection key={`h${revision}`} />}
    </section>
  </>;
}

export function ApplicationHistory({ applicationId }: { applicationId: number }) {
  const [events, setEvents] = React.useState<ApplicationEventView[] | null>(null);
  React.useEffect(() => { fetch(`/api/applications/${applicationId}/events`, { cache: 'no-store' }).then((r) => r.ok ? r.json() : []).then(setEvents); }, [applicationId]);
  if (!events) return <p className="muted">{t('Cargando historial…')}</p>;
  if (events.length === 0) return <p className="muted">{t('Sin eventos registrados.')}</p>;
  return <ol className="timeline">{events.map((e, i) => <li key={i}>
    <b>{e.from !== e.to ? `${e.from ? applicationStatusLabels[e.from] || e.from : t('Inicio')} → ${applicationStatusLabels[e.to] || e.to}` : t('Correo vinculado')}</b>
    <span className="muted"> · {new Date(e.at).toLocaleString(locale())} · {e.source === 'email' ? t('detectado en Gmail') : e.source === 'submission' ? t('envío') : t('tú')}</span>
    {e.detail && <p>{e.detail}</p>}
  </li>)}</ol>;
}
