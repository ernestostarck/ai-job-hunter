import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, PageHeader } from '../ui';
import { CV, safeHref, responseError, FormFieldView, Preview, SubmissionView, submissionStateLabels, channelLabels, fieldStatusLabels, fieldValue } from '../shared';

export function SubmitPanel({ packageId, onSubmitted }: { packageId: number; onSubmitted: () => void }) {
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [consents, setConsents] = React.useState<string[]>([]);
  const [acknowledge, setAcknowledge] = React.useState(false);
  const [authorized, setAuthorized] = React.useState(false);
  const [busy, setBusy] = React.useState(true);
  const [error, setError] = React.useState('');
  const [result, setResult] = React.useState<SubmissionView | null>(null);

  async function load() {
    setBusy(true); setError('');
    try {
      const response = await fetch(`/api/submissions/preview/${packageId}`, { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo preparar la vista previa.'));
      const data: Preview = await response.json();
      setPreview(data);
      if (data.questions_added.length) onSubmitted();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo preparar la vista previa.')); }
    finally { setBusy(false); }
  }
  React.useEffect(() => { load(); }, [packageId]);

  async function submit() {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/submissions', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ package_id: packageId, confirm: true, consents, acknowledge_exclusions: acknowledge }) });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo enviar.'));
      setResult(await response.json()); onSubmitted();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo enviar.')); }
    finally { setBusy(false); }
  }

  if (result) return <div className="submit-panel">
    <Alert tone={result.state === 'confirmed' ? 'success' : result.state === 'failed' ? 'error' : result.channel === 'assisted' ? 'info' : 'warning'}>
      {result.channel === 'assisted' ? t('Envío asistido iniciado: postula en el formulario del empleador con los datos y documentos congelados, y registra el comprobante en la pestaña Envíos.')
        : result.state === 'confirmed' ? tf('Postulación confirmada. Comprobante {0} verificado contra la plataforma.', result.receipt?.receipt_id)
        : tf('Estado: {0}. {1} Sigue el resultado en la pestaña Envíos.', submissionStateLabels[result.state], result.last_error || '')}
    </Alert>
  </div>;
  if (!preview) return <div className="submit-panel">{error ? <Alert tone="error">{error}</Alert> : <p className="muted">{t('Leyendo el formulario…')}</p>}</div>;
  const consentsOk = preview.consents.every((c) => !c.required || consents.includes(c.name));
  const ready = preview.can_submit && consentsOk && authorized && (!preview.requires_exclusion_ack || acknowledge);
  return <div className="submit-panel">
    <h3 className="package-subtitle">{t('Envío ·')}{' '}{preview.channel_label}</h3>
    <p className="muted">{t('Hoy:')}{' '}{preview.usage.used}{' '}{t('de')}{' '}{preview.usage.limit}{' '}{t('postulaciones (incluye las que están en curso).')}</p>
    {error && <Alert tone="error">{error}</Alert>}
    {preview.questions_added.length > 0 && <Alert tone="warning">{t('El formulario pide')}{' '}{preview.questions_added.length}{' '}{t('preguntas que tu postulación no respondía. Se agregaron como pendientes: respóndelas arriba, guarda y vuelve a aprobar.')}</Alert>}
    <div className="field-table">{preview.fields.map((field) => <div className={`field-row field-${field.status}`} key={field.name}>
      <span><b>{field.label}</b>{field.required && <em className="muted"> · {t('obligatorio')}</em>}</span>
      <span className="field-value">{fieldValue(field)}</span>
      <span className="muted">{field.status === 'ok' ? field.source : fieldStatusLabels[field.status]}</span>
    </div>)}</div>
    {preview.blocking.map((item) => <p className="eval-line eval-exclusion" key={item}>✕ {item}</p>)}
    <details className="policy-hint"><summary>{t('Política v')}{preview.policy.version}: {preview.policy.outcome === 'allowed' ? t('cumple todas las reglas') : tf('{0} reglas no se cumplen', preview.policy.reasons.filter((r) => !r.ok).length)}{' '}{t('(informativo: tú decides este envío)')}</summary>
      <ul className="reason-list">{preview.policy.reasons.map((r, i) => <li key={i} className={r.ok ? 'reason-ok' : `reason-${r.kind}`}><b>{r.ok ? '✓' : '✕'} {t(r.rule)}:</b> {r.detail}</li>)}</ul></details>
    {preview.consents.length > 0 && <div className="consent-box"><p><b>{t('Consentimientos que pide la plataforma')}</b> (nunca se marcan solos):</p>
      {preview.consents.map((c) => <label className="check-label" key={c.name}><input type="checkbox" checked={consents.includes(c.name)}
        onChange={(e) => setConsents((current) => e.target.checked ? [...current, c.name] : current.filter((n) => n !== c.name))} />{c.label}</label>)}</div>}
    {preview.requires_exclusion_ack && <label className="check-label"><input type="checkbox" checked={acknowledge} onChange={(e) => setAcknowledge(e.target.checked)} />{t('La oferta tiene requisitos excluyentes y aun así quiero postular.')}</label>}
    <label className="check-label"><input type="checkbox" checked={authorized} onChange={(e) => setAuthorized(e.target.checked)} />{t('Revisé cada dato y autorizo este envío a esta oferta.')}</label>
    <div className="row-actions package-actions">
      <button className="button-secondary" disabled={busy} onClick={load}>{t('Actualizar vista previa')}</button>
      <button disabled={busy || !ready} onClick={submit}>{busy ? t('Procesando…') : preview.channel === 'pilot_ats' ? t('Enviar postulación') : t('Iniciar envío asistido')}</button>
    </div>
  </div>;
}

export function EvidenceForm({ item, onChange }: { item: SubmissionView; onChange: (s: SubmissionView) => void }) {
  const [textValue, setTextValue] = React.useState('');
  const [code, setCode] = React.useState('');
  const [file, setFile] = React.useState<File | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const body = new FormData(); body.append('confirmation_text', textValue); body.append('confirmation_code', code);
    if (file) body.append('file', file);
    try {
      const response = await fetch(`/api/submissions/${item.id}/evidence`, { method: 'POST', body });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo registrar el comprobante.'));
      onChange(await response.json());
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo registrar el comprobante.')); }
    finally { setBusy(false); }
  }
  return <form className="form-grid evidence-form" onSubmit={save}>
    <h4 className="wide">{t('Registrar comprobante')}</h4>
    <p className="muted wide">{t('Sin comprobante la postulación no se da por enviada. Pega el texto del correo o de la página de confirmación, o adjunta una captura o PDF.')}</p>
    <label className="wide">{t('Texto de la confirmación')}<textarea rows={3} maxLength={20000} value={textValue} onChange={(e) => setTextValue(e.target.value)} /></label>
    <label>{t('Código o número de postulación (opcional)')}<input maxLength={100} value={code} onChange={(e) => setCode(e.target.value)} /></label>
    <label>{t('Captura o PDF (máx. 5 MB)')}<input type="file" accept="image/png,image/jpeg,application/pdf" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
    {error && <div className="wide"><Alert tone="error">{error}</Alert></div>}
    <button disabled={busy || (textValue.trim().length < 20 && !file)}>{busy ? t('Guardando…') : t('Confirmar envío')}</button>
  </form>;
}

export function SubmissionDetail({ item, onChange }: { item: SubmissionView; onChange: (s: SubmissionView) => void }) {
  const [copied, setCopied] = React.useState('');
  async function copy(field: FormFieldView) {
    await navigator.clipboard.writeText(field.value || ''); setCopied(field.name); window.setTimeout(() => setCopied(''), 1500);
  }
  return <div className="submission-detail">
    {item.channel === 'assisted' && item.state === 'ready' && <>
      <Alert tone="info">{t('1) Abre el')} <a href={safeHref(item.offer.url)} target="_blank" rel="noopener noreferrer">{t('aviso del empleador ↗')}</a>{t('. 2) Copia cada dato y adjunta los documentos congelados. 3) Registra el comprobante.')}</Alert>
      <div className="field-table">{item.fields.filter((f) => f.type !== 'file').map((field) => <div className="field-row" key={field.name}>
        <span><b>{field.label}</b></span><span className="field-value">{field.value || '—'}</span>
        <span>{field.value && <button className="button-secondary button-small" onClick={() => copy(field)}>{copied === field.name ? t('Copiado') : t('Copiar')}</button>}</span>
      </div>)}</div>
    </>}
    <div className="row-actions">{item.documents.map((doc) => <a className="button-link" key={doc.kind} href={`/api/submissions/${item.id}/documents/${doc.kind}`} title={`SHA-256 ${doc.sha256}`}>{doc.kind === 'cv' ? 'CV congelado' : t('Carta congelada')}</a>)}
      {item.evidence?.file && <a className="button-link" href={`/api/submissions/${item.id}/documents/evidence`}>{t('Comprobante adjunto')}</a>}</div>
    {item.channel === 'assisted' && item.state === 'ready' && <EvidenceForm item={item} onChange={onChange} />}
    {item.receipt && <p className="eval-line package-ok">✓ {tf('Comprobante {0} · recibido {1}', item.receipt.receipt_id, new Date(item.receipt.received_at).toLocaleString(locale()))}{' '}{t('· verificado (clave de idempotencia y huellas de los adjuntos).')}</p>}
    {item.evidence && <p className="eval-line package-ok">✓ {tf('Comprobante registrado {0}', new Date(item.evidence.recorded_at).toLocaleString(locale()))}{item.evidence.code ? tf(' · código {0}', item.evidence.code) : ''}{item.evidence.file ? ` · ${item.evidence.file.filename}` : ''}</p>}
    {item.evidence?.warnings.map((w) => <p className="eval-line eval-pending" key={w}>? {w}</p>)}
    {item.consents.length > 0 && <p className="muted">{t('Consentimientos otorgados:')}{' '}{item.consents.map((c) => `${c.label} (${new Date(c.given_at).toLocaleString(locale())})`).join(' · ')}</p>}
    <h4>{t('Historial')}</h4>
    <ol className="timeline">{(item.events || []).map((e, i) => <li key={i}><b>{submissionStateLabels[e.to] || e.to}</b> <span className="muted">· {new Date(e.at).toLocaleString(locale())} · {e.actor === 'user' ? t('tú') : 'sistema'}</span>{e.detail && <p>{e.detail}</p>}</li>)}</ol>
  </div>;
}

export function SubmissionsPanel() {
  const [items, setItems] = React.useState<SubmissionView[]>([]);
  const [usage, setUsage] = React.useState<{ used: number; limit: number; pilot_enabled: boolean } | null>(null);
  const [open, setOpen] = React.useState<SubmissionView | null>(null);
  const [busy, setBusy] = React.useState<number | null>(null);
  const [error, setError] = React.useState('');
  async function load() {
    const [list, usageResponse] = await Promise.all([fetch('/api/submissions', { cache: 'no-store' }), fetch('/api/submissions/usage', { cache: 'no-store' })]);
    if (!list.ok) { setError(await responseError(list, 'No se pudieron cargar los envíos.')); return; }
    setItems(await list.json()); if (usageResponse.ok) setUsage(await usageResponse.json());
  }
  React.useEffect(() => { load(); const timer = window.setInterval(load, 15000); return () => window.clearInterval(timer); }, []);
  async function toggle(item: SubmissionView) {
    if (open?.id === item.id) { setOpen(null); return; }
    const response = await fetch(`/api/submissions/${item.id}`, { cache: 'no-store' });
    if (response.ok) setOpen(await response.json());
  }
  async function act(item: SubmissionView, action: 'retry' | 'cancel') {
    if (action === 'cancel' && !window.confirm(t('¿Cancelar este envío? Podrás crear uno nuevo después.'))) return;
    setBusy(item.id); setError('');
    try {
      const response = await fetch(`/api/submissions/${item.id}/${action}`, { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo completar la acción.'));
      setOpen(await response.json()); await load();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo completar la acción.')); }
    finally { setBusy(null); }
  }
  const changed = (updated: SubmissionView) => { setOpen(updated); load(); };
  const count = (states: string[]) => items.filter((i) => states.includes(i.state)).length;
  return <>
    <section className="stats">
      <article><small>{t('HOY')}</small><strong>{usage ? `${usage.used}/${usage.limit}` : '—'}</strong></article>
      <article><small>{t('CONFIRMADOS')}</small><strong>{count(['confirmed'])}</strong></article>
      <article><small>{t('EN CURSO')}</small><strong>{count(['ready', 'submitting', 'retry_wait', 'uncertain'])}</strong></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Envíos')}</h2><p className="muted">Cada envío exige tu autorización explícita y queda con comprobante verificable. Ninguno se da por enviado sin comprobante; un resultado incierto se consulta antes de reintentar.</p></div>
        <button className="button-secondary" onClick={load}>{t('Actualizar')}</button></div>
      {usage && !usage.pilot_enabled && <p className="muted">{t('ATS piloto desactivado (PILOT_ATS_URL vacío).')}</p>}
      {error && <Alert tone="error">{error}</Alert>}
      {items.length === 0 ? <p className="empty-state">{t('Aún no hay envíos. Apruébalos en la Bandeja y pulsa «Enviar…».')}</p> : items.map((item) => <article className="offer-card" key={item.id}>
        <div className="offer-head">
          <div><h3>{item.offer.title}</h3><p className="muted">{item.offer.company || t('Empresa no indicada')} · {channelLabels[item.channel]} · {tf('intento {0}/{1} · creado {2}', item.attempts, item.max_attempts, new Date(item.created_at).toLocaleString(locale()))}</p></div>
          <div className="offer-side"><span className={`status-pill submission-${item.state}`}>{submissionStateLabels[item.state]}</span></div>
        </div>
        {item.last_error && item.state !== 'confirmed' && <p className="eval-line eval-exclusion">{item.last_error}</p>}
        {item.state === 'retry_wait' && item.next_attempt_at && <p className="muted">{t('Reintento automático:')}{' '}{new Date(item.next_attempt_at).toLocaleString(locale())}{' '}{t('(misma clave de idempotencia).')}</p>}
        <div className="row-actions">
          <button className="button-secondary offer-toggle" onClick={() => toggle(item)}>{open?.id === item.id ? t('Cerrar') : t('Ver detalle')}</button>
          {item.channel === 'pilot_ats' && ['retry_wait', 'uncertain'].includes(item.state) && <button disabled={busy === item.id} onClick={() => act(item, 'retry')}>{item.state === 'uncertain' ? t('Consultar estado') : t('Reintentar ahora')}</button>}
          {['ready', 'retry_wait'].includes(item.state) && <button className="button-danger" disabled={busy === item.id} onClick={() => act(item, 'cancel')}>{t('Cancelar')}</button>}
        </div>
        {open?.id === item.id && <SubmissionDetail item={open} onChange={changed} />}
      </article>)}
    </section>
  </>;
}
