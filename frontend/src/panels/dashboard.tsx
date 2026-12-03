import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, Icon, PageHeader } from '../ui';
import { AreaMetrics, areaIcon, areaLabel,responseError, modeInfo, Metrics, ReportPreview, ReportRunView, Section, pct, pendingInfo, reportStatusLabels } from '../shared';

export function FunnelChart({ rows }: { rows: Metrics['funnel'] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return <div className="funnel" role="img" aria-label={t('Embudo de postulación')}>{rows.map((r, i) => {
    const previous = i > 0 ? rows[i - 1].value : null;
    const conversion = previous ? tf(' · {0} % de la etapa anterior', Math.round((r.value / previous) * 100)) : '';
    return <div className="funnel-row" key={r.key} title={`${t(r.label)}: ${r.value}${conversion}`}>
      <span className="funnel-label">{t(r.label)}</span>
      <span className="funnel-track"><span className="funnel-bar" style={{ width: `${Math.max(r.value ? 2 : 0, (r.value / max) * 100)}%` }} /></span>
      <span className="funnel-value">{r.value}</span>
    </div>;
  })}</div>;
}

export function WeeklyChart({ title, rows, field }: { title: string; rows: Metrics['weekly']; field: 'submitted' | 'responses' }) {
  const max = Math.max(1, ...rows.map((r) => r[field]));
  const total = rows.reduce((sum, r) => sum + r[field], 0);
  return <figure className="mini-chart"><figcaption><b>{title}</b> <span className="muted">· {total}{' '}{t('en')}{' '}{rows.length}{' '}{t('semanas')}</span></figcaption>
    <div className="columns" role="img" aria-label={tf('{0} por semana', title)}>{rows.map((r) => <div className="column" key={r.week}
      title={tf('Semana del {0}: {1}', new Date(r.week + 'T12:00:00').toLocaleDateString(locale()), r[field])}>
      <span className="column-bar" style={{ height: `${(r[field] / max) * 100}%` }} />
    </div>)}</div>
    <div className="column-axis"><span>{new Date(rows[0]?.week + 'T12:00:00').toLocaleDateString(locale(), { day: 'numeric', month: 'short' })}</span><span>{t('esta semana')}</span></div>
  </figure>;
}

// Las tres áreas de búsqueda: embudo propio, tecnologías más pedidas y brechas de cada una.
function AreasSection({ rows, onOpen }: { rows: AreaMetrics[]; onOpen: () => void }) {
  return <section className="panel">
    <div className="section-heading"><div><h2>{t('Áreas de búsqueda')}</h2>
      <p className="muted">{t('Cada oferta vigente cuenta en todas las áreas que le corresponden; las evaluadas, preparadas y enviadas cuentan en el área con la que se evaluaron o prepararon.')}</p></div>
      <button className="button-secondary" onClick={onOpen}>{t('Ver ofertas')}</button></div>
    <div className="area-grid">{rows.map((a) => {
      const steps: [string, number][] = [[t('Aptas'), a.apta], [t('Preparadas'), a.prepared], [t('Enviadas'), a.submitted], [t('Respuestas'), a.responded]];
      return <article className={`area-card area-${a.profile_type}`} key={a.profile_type}>
        <header><span className="area-icon"><Icon name={areaIcon[a.profile_type] || 'spark'} size={18} /></span><b>{areaLabel(a.profile_type)}</b></header>
        <div className="area-main"><strong>{a.offers}</strong><span className="muted">{t('ofertas vigentes')}</span></div>
        <div className="area-steps">{steps.map(([label, value]) => <div key={label} title={`${label}: ${value}`}><b>{value}</b><span>{label}</span></div>)}</div>
        <div className="area-score">
          <div className="area-score-head"><span>{t('Puntaje medio')}</span><b>{a.avg_score ?? '—'}</b></div>
          <span className="area-meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={a.avg_score ?? 0} aria-label={t('Puntaje medio')}>
            <span style={{ width: `${a.avg_score ?? 0}%` }} /></span>
          <span className="muted">{tf('Tasa de respuesta {0}', pct(a.response_rate))}</span>
        </div>
        <div className="area-tags"><span className="area-label">{t('Más pedidas')}</span>
          <div className="area-chips">{a.top_tags.length ? a.top_tags.map((x) => <span className="chip" key={x.tag} title={tf('{0} ofertas', x.count)}>{x.tag}<small>{x.count}</small></span>) : <span className="muted">—</span>}</div></div>
        <div className="area-tags"><span className="area-label" title={t('Te las piden en ofertas a tu alcance y no las acreditas en tu perfil')}>{t('Brechas')}</span>
          <div className="area-chips">{a.top_gaps.length ? a.top_gaps.map((x) => <span className="chip chip-gap" key={x.tag} title={tf('{0} ofertas', x.count)}>{x.tag}<small>{x.count}</small></span>) : <span className="muted">{t('Sin brechas en ofertas alcanzables')}</span>}</div></div>
      </article>;
    })}</div>
  </section>;
}

export function ReportCard() {
  const [preview, setPreview] = React.useState<ReportPreview | null>(null);
  const [history, setHistory] = React.useState<ReportRunView[]>([]);
  const [show, setShow] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState('');
  async function load() {
    const [p, h] = await Promise.all([fetch('/api/reports/preview', { cache: 'no-store' }), fetch('/api/reports/history', { cache: 'no-store' })]);
    if (p.ok) setPreview(await p.json()); if (h.ok) setHistory(await h.json());
  }
  React.useEffect(() => { load(); }, []);
  async function sendNow() {
    setBusy(true); setMessage('');
    const response = await fetch('/api/reports/send-now', { method: 'POST' });
    const data = response.ok ? await response.json() : null;
    setMessage(data ? (data.status === 'sent' ? t('Reporte enviado. La recepción se verificará en tu buzón en unos minutos (o pulsa «Verificar recepción»).') : tf('No se envió: {0}', data.error)) : await responseError(response, 'No se pudo enviar.'));
    setBusy(false); load();
  }
  async function authorizeSend() {
    setBusy(true); setMessage('');
    const response = await fetch('/api/gmail/connect?purpose=send', { method: 'POST' });
    if (!response.ok) { setMessage(await responseError(response, 'No se pudo iniciar la autorización.')); setBusy(false); return; }
    const data = await response.json();
    if (data.authorization_url?.startsWith('https://accounts.google.com/')) window.location.assign(data.authorization_url);
  }
  async function revokeSend() {
    if (!window.confirm(t('Se revocará el permiso de envío en Google. El seguimiento de correos (lectura) sigue activo. ¿Continuar?'))) return;
    await fetch('/api/gmail/disconnect?purpose=send', { method: 'POST' }); load();
  }
  async function verify(run: ReportRunView) {
    const response = await fetch(`/api/reports/${run.id}/verify`, { method: 'POST' });
    const data = response.ok ? await response.json() : null;
    setMessage(data ? (data.verified ? t('Recepción verificada: el reporte está en tu buzón.') : t('Aún no aparece en tu buzón; vuelve a intentarlo en unos minutos.')) : await responseError(response, 'No se pudo verificar.'));
    load();
  }
  return <section className="panel">
    <div className="section-heading"><div><h2>{t('Reporte diario')}</h2>
      <p className="muted">{preview ? tf('Se envía cada día a las {0}. Asunto de hoy: «{1}».', preview.report_time, preview.subject) : t('Cargando…')}</p></div>
      <div className="row-actions">
        <button className="button-secondary" onClick={() => setShow(!show)}>{show ? t('Ocultar vista previa') : t('Ver vista previa')}</button>
        <a className="button-link" href="/api/reports/preview.eml">{t('Descargar .eml')}</a>
        <button disabled={busy || !preview?.channel} title={preview?.channel ? '' : t('Autoriza el envío con Gmail o configura SMTP')} onClick={sendNow}>{busy ? t('Enviando…') : t('Enviar ahora')}</button>
      </div></div>
    {preview && <p className="muted">{t('Canal de envío:')} <b>{preview.channel === 'smtp' ? 'SMTP' : preview.channel === 'gmail_api' ? t('Gmail (permiso de solo envío, solo a tu dirección)') : 'ninguno'}</b>
      {!preview.smtp_configured && (preview.gmail_send
        ? <> · <button className="button-secondary button-small" onClick={revokeSend}>{t('Revocar permiso de envío')}</button></>
        : <> · <button className="button-small" disabled={busy} onClick={authorizeSend}>{t('Autorizar envío con Gmail')}</button></>)}</p>}
    {preview && !preview.channel && <Alert tone="warning">{t('El reporte se genera y registra, pero no sale. Opción recomendada:')} <b>{t('Autorizar envío con Gmail')}</b> {t('(un permiso aparte, que solo puede enviar y solo a tu dirección). Alternativa: SMTP con una contraseña de aplicación en')} <code>secrets/smtp_password.txt</code> {t('y')} <code>SMTP_USER</code>/<code>SMTP_FROM</code> {t('en')} <code>.env</code>.</Alert>}
    {message && <Alert tone="info">{message}</Alert>}
    {show && preview && <iframe className="report-frame" title={t('Vista previa del reporte')} sandbox="" srcDoc={preview.html} />}
    <h3 className="package-subtitle">{t('Historial')}</h3>
    {history.length === 0 ? <p className="empty-state">{t('Aún no hay envíos registrados.')}</p> : <div className="list">{history.slice(0, 10).map((r) => <article className="row" key={r.id}>
      <div><b>{new Date(r.report_date + 'T12:00:00').toLocaleDateString(locale())}</b> <span className={`tag report-${r.status}`}>{reportStatusLabels[r.status]}</span>
        <p>{r.trigger === 'manual' ? t('Manual') : t('Programado')} · {new Date(r.created_at).toLocaleString(locale())}{r.recipient ? tf(' · a {0}', r.recipient) : ''}{r.error ? ` · ${r.error}` : ''}</p></div>
      <div className="row-actions"><span className="muted">{r.channel === 'gmail_api' ? 'Gmail' : r.channel === 'smtp' ? 'SMTP' : ''} · {tf('{0} enviadas · {1} cambios', r.summary.sent ?? 0, r.summary.changes ?? 0)}</span>
        {r.status === 'sent' && (r.verified_at ? <span className="tag health-ok">✓ {tf('Recibido {0}', new Date(r.verified_at).toLocaleTimeString(locale()))}</span>
          : <button className="button-secondary button-small" onClick={() => verify(r)}>{t('Verificar recepción')}</button>)}</div></article>)}</div>}
  </section>;
}

export function DashboardPanel({ go }: { go: (section: Section) => void }) {
  const [data, setData] = React.useState<Metrics | null>(null);
  const [sandbox, setSandbox] = React.useState(false);
  const [error, setError] = React.useState('');
  React.useEffect(() => {
    fetch(`/api/metrics?include_sandbox=${sandbox}`, { cache: 'no-store' })
      .then(async (r) => r.ok ? setData(await r.json()) : setError(await responseError(r, 'No se pudieron cargar las métricas.')));
  }, [sandbox]);
  if (!data) return <section className="panel">{error ? <Alert tone="error">{error}</Alert> : <p className="muted">{t('Cargando…')}</p>}</section>;
  const k = data.kpis;
  const pendingRows = pendingInfo.filter(([key]) => data.pending[key]);
  const h = data.health;
  const healthRows: [boolean, string, string][] = [
    [h.discovery.ok, 'Búsqueda de ofertas', `${h.discovery.status || t('sin ejecuciones')}${h.discovery.last_run_at ? ` · ${new Date(h.discovery.last_run_at).toLocaleString(locale())}` : ''}`],
    [h.gmail.ok, 'Gmail', `${h.gmail.status === 'connected' ? t('conectado') : h.gmail.status}${h.gmail.last_sync_at ? ` · ${new Date(h.gmail.last_sync_at).toLocaleString(locale())}` : ''}`],
    [h.autonomy.ok, 'Autonomía', h.autonomy.paused ? tf('detenida: {0}', h.autonomy.paused_reason) : tf('modo {0}', modeInfo[h.autonomy.mode]?.[0] ?? h.autonomy.mode)],
    [!!h.backup?.ok, 'Respaldos', h.backup?.last_backup ? tf('último {0}{1}{2}', new Date(h.backup.last_backup.at).toLocaleString(locale()), h.backup.check_ok ? '' : ' · sin prueba reciente', h.backup.failed.length ? t(' · último intento fallido') : '') : 'sin respaldos'],
    [!!(h.report.ok ?? h.report.smtp_configured), 'Reporte diario', `${h.report.smtp_configured ? 'SMTP' : h.report.gmail_send ? t('Gmail (solo envío)') : t('sin canal de envío')} · ${h.report.report_time}`],
  ];
  return <>
    <section className="stats">
      <article><small>{t('ENVIADAS · 7 DÍAS')}</small><strong>{k.submitted_last_7_days}</strong><span className="muted">{k.submitted}{' '}{t('en total')}</span></article>
      <article><small>{t('TASA DE RESPUESTA')}</small><strong>{pct(k.response_rate)}</strong><span className="muted">{tf('{0} rechazos', k.rejected)}</span></article>
      <article><small>{t('ENTREVISTA O PRUEBA')}</small><strong>{pct(k.interview_rate)}</strong><span className="muted">{tf('{0} ofertas recibidas', k.offers_received)}</span></article>
      <article><small>{t('DÍAS HASTA RESPUESTA')}</small><strong>{k.median_days_to_response ?? '—'}</strong><span className="muted">{t('mediana')}</span></article>
      <article><small>{t('APTAS VIGENTES')}</small><strong>{k.apta_active}</strong></article>
    </section>
    <AreasSection rows={data.by_area} onOpen={() => go('offers')} />
    <section className="panel dashboard-grid">
      <div><h2>{t('Espera tu acción')}</h2>
        {pendingRows.length === 0 ? <p className="empty-state">{t('Nada pendiente.')}</p> : <div className="list">{pendingRows.map(([key, label, section]) =>
          <button className="pending-row" key={key} onClick={() => go(section)}><span>{label}</span><b>{data.pending[key]}</b></button>)}</div>}
      </div>
      <div><h2>{t('Estado del sistema')}</h2><ul className="health-list">{healthRows.map(([ok, label, detail]) =>
        <li key={label}><span className={ok ? 'tag health-ok' : 'tag health-bad'}>{ok ? '✓ OK' : t('! Revisar')}</span> <b>{t(label)}</b> <span className="muted">· {detail}</span></li>)}</ul></div>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Embudo de postulación')}</h2><p className="muted">{t('Pasa el cursor por una barra para ver la conversión respecto de la etapa anterior.')}</p></div>
        <label className="check-label"><input type="checkbox" checked={sandbox} onChange={(e) => setSandbox(e.target.checked)} />{t('Incluir el ATS piloto (sandbox)')}</label></div>
      <FunnelChart rows={data.funnel} />
      <div className="mini-charts"><WeeklyChart title={t('Postulaciones enviadas')} rows={data.weekly} field="submitted" /><WeeklyChart title={t('Respuestas de empresas')} rows={data.weekly} field="responses" /></div>
      <details className="data-table"><summary>{t('Ver datos semanales en tabla')}</summary><table><thead><tr><th>{t('Semana')}</th><th>{t('Enviadas')}</th><th>{t('Respuestas')}</th></tr></thead>
        <tbody>{data.weekly.map((w) => <tr key={w.week}><td>{new Date(w.week + 'T12:00:00').toLocaleDateString(locale())}</td><td>{w.submitted}</td><td>{w.responses}</td></tr>)}</tbody></table></details>
    </section>
    <section className="panel">
      <h2>{t('Por fuente')}</h2><table className="data-grid"><thead><tr><th>{t('Fuente')}</th><th>{t('Ofertas')}</th><th>{t('Aptas')}</th><th>{t('Enviadas')}</th><th>{t('Respuestas')}</th></tr></thead>
        <tbody>{data.by_source.map((s) => <tr key={s.source}><td>{s.label}</td><td>{s.offers}</td><td>{s.apta}</td><td>{s.submitted}</td><td>{s.responded}</td></tr>)}</tbody></table>
    </section>
    <ReportCard />
  </>;
}
