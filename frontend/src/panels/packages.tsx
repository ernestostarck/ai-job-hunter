import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, PageHeader } from '../ui';
import { CV, areaLabel, profileTypes, safeHref, responseError, decisionLabels, Package, packageStatusLabels, canSend, submissionStateLabels } from '../shared';
import { SubmitPanel } from './submissions';

export function PackageEditor({ item, onChange, onReload }: { item: Package; onChange: (updated: Package) => void; onReload: () => void }) {
  const [sending, setSending] = React.useState(false);
  const [letter, setLetter] = React.useState(item.cover_letter);
  const [answers, setAnswers] = React.useState(item.answers);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const dirty = letter !== item.cover_letter || answers.some((a, i) => a.answer !== item.answers[i]?.answer);
  React.useEffect(() => { setLetter(item.cover_letter); setAnswers(item.answers); }, [item]);

  async function patch(body: object, fallback: string) {
    setBusy(true); setError('');
    try {
      const response = await fetch(`/api/packages/${item.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!response.ok) throw new Error(await responseError(response, fallback));
      onChange(await response.json());
    } catch (cause) { setError(cause instanceof Error ? cause.message : t(fallback)); }
    finally { setBusy(false); }
  }
  async function regenerate() {
    if (!window.confirm(t('Se regenerarán el CV, la carta y las respuestas desde tu perfil verificado. Se perderán tus ediciones. ¿Continuar?'))) return;
    setBusy(true); setError('');
    try {
      const response = await fetch(`/api/packages/prepare/${item.offer_id}?regenerate=true&force=true`, { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo regenerar.'));
      onChange(await response.json());
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo regenerar.')); }
    finally { setBusy(false); }
  }
  const save = () => patch({ cover_letter: letter, answers: answers.map(({ question, answer }) => ({ question, answer })) }, 'No se pudieron guardar los cambios.');

  return <div className="package-editor">
    {error && <Alert tone="error">{error}</Alert>}
    {item.notes.map((note) => <Alert tone="warning" key={note}>{note}</Alert>)}
    <div className="package-keywords">
      <p><b>{t('Palabras clave que acreditas:')}</b> {item.keywords_matched.map((k) => <span className="tag tag-tech" key={k}>{k}</span>)}</p>
      {item.keywords_missing.length > 0 && <p><b>Pide y no acreditas (no se agregaron):</b> {item.keywords_missing.map((k) => <span className="tag tag-muted" key={k}>{k}</span>)}</p>}
    </div>
    <label className="wide">{t('Carta de presentación')}<textarea rows={14} value={letter} onChange={(e) => setLetter(e.target.value)} /></label>
    {item.validation.map((issue) => <p className={`eval-line ${issue.level === 'error' ? 'eval-exclusion' : 'eval-pending'}`} key={issue.message}>{issue.level === 'error' ? '✕' : '?'} {issue.message}</p>)}
    {item.validation.length === 0 && <p className="eval-line package-ok">{t('✓ La carta solo usa hechos de tu perfil verificado.')}</p>}
    <h3 className="package-subtitle">{t('Respuestas de postulación')}</h3>
    {answers.map((answer, index) => <label className="wide package-answer" key={answer.question}>
      <span>{answer.question} {answer.status === 'pending' && !answer.answer.trim() ? <em className="tag tag-warn">{t('Pendiente')}</em> : answer.source && <em className="muted">· {answer.source}</em>}</span>
      {answer.options ? <select value={answer.answer} onChange={(e) => setAnswers((current) => current.map((a, i) => i === index ? { ...a, answer: e.target.value } : a))}>
        <option value="">{t('Elige una opción del formulario…')}</option>{answer.options.map((o) => <option key={o} value={o}>{o}</option>)}</select>
        : <textarea rows={2} value={answer.answer} placeholder={t('Sin información en tu perfil: complétala tú o déjala pendiente.')} onChange={(e) => setAnswers((current) => current.map((a, i) => i === index ? { ...a, answer: e.target.value } : a))} />}
    </label>)}
    <div className="row-actions package-actions">
      <a className="button-link" href={`/api/packages/${item.id}/cv`}>{t('Descargar CV')}</a>
      <a className="button-link" href={`/api/packages/${item.id}/letter`}>{t('Descargar carta')}</a>
      <button className="button-secondary" disabled={busy} onClick={regenerate}>{t('Regenerar')}</button>
      <button className="button-secondary" disabled={busy || !dirty} onClick={save}>{busy ? t('Guardando…') : t('Guardar cambios')}</button>
      {item.status !== 'discarded' && <button className="button-danger" disabled={busy} onClick={() => patch({ status: 'discarded' }, 'No se pudo descartar.')}>{t('Descartar')}</button>}
      {item.status !== 'draft' && <button className="button-secondary" disabled={busy} onClick={() => patch({ status: 'draft' }, 'No se pudo cambiar el estado.')}>{t('Volver a borrador')}</button>}
      {item.status !== 'approved' && <button disabled={busy || dirty || !item.can_approve} title={item.can_approve ? '' : t('Resuelve los errores de validación y las preguntas pendientes')} onClick={() => patch({ status: 'approved' }, 'No se pudo aprobar.')}>{t('Aprobar')}</button>}
    </div>
    {!item.can_approve && item.status !== 'approved' && <p className="muted">{t('Para aprobar:')}{' '}{item.validation_errors}{' '}{t('errores de validación y')}{' '}{item.pending_questions}{' '}{t('preguntas pendientes. Aprobar no envía nada.')}</p>}
    {item.status === 'approved' && canSend(item) && !sending && <div className="row-actions package-actions"><button onClick={() => setSending(true)}>{t('Enviar…')}</button><span className="muted">{t('Muestra exactamente qué se enviará y pide tu autorización.')}</span></div>}
    {item.status === 'approved' && canSend(item) && sending && <SubmitPanel packageId={item.id} onSubmitted={onReload} />}
  </div>;
}

export function PackagesPanel() {
  const [sendingId, setSendingId] = React.useState<number | null>(null);
  const [items, setItems] = React.useState<Package[]>([]);
  const [status, setStatus] = React.useState('');
  const [open, setOpen] = React.useState<number | null>(null);
  const [error, setError] = React.useState('');
  async function load() {
    const response = await fetch(`/api/packages${status ? `?status=${status}` : ''}`, { cache: 'no-store' });
    if (!response.ok) { setError(await responseError(response, 'No se pudo cargar la bandeja.')); return; }
    setItems(await response.json());
  }
  React.useEffect(() => { load(); }, [status]);
  const update = (updated: Package) => setItems((current) => current.map((item) => item.id === updated.id ? updated : item));
  const counts = (s: string) => items.filter((item) => item.status === s).length;

  return <>
    <section className="stats">
      <article><small>{t('POR REVISAR')}</small><strong>{counts('draft')}</strong></article>
      <article><small>{t('APROBADAS SIN ENVIAR')}</small><strong>{items.filter((i) => i.status === 'approved' && canSend(i)).length}</strong></article>
      <article><small>{t('ENVIADAS')}</small><strong>{items.filter((i) => i.submission?.state === 'confirmed').length}</strong></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Bandeja de postulaciones')}</h2><p className="muted">{t('CV adaptado, carta y respuestas preparados solo con tu perfil verificado. Nada se envía sin tu autorización explícita.')}</p></div>
        <label>{t('Estado')}<select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{t('Todos')}</option>{Object.entries(packageStatusLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label></div>
      {error && <Alert tone="error">{error}</Alert>}
      {items.length === 0 ? <p className="empty-state">{t('Aún no hay postulaciones preparadas. Prepáralas desde la pestaña Ofertas.')}</p> : items.map((item) => <article className="offer-card" key={item.id}>
        <div className="offer-head">
          <div><h3>{item.offer.source === 'pilot' ? item.offer.title : <a href={safeHref(item.offer.url)} target="_blank" rel="noopener noreferrer">{item.offer.title} ↗</a>}</h3>
            <p className="muted">{item.offer.company || t('Empresa no indicada')} · {areaLabel(item.profile_type)} · {item.language === 'en' ? t('Inglés') : t('Español')} · {tf('actualizada {0}', new Date(item.updated_at).toLocaleString(locale()))}</p></div>
          <div className="offer-side">
            {item.offer.score !== null && <div className={`score score-${item.offer.decision}`}><strong>{item.offer.score}</strong><span>{decisionLabels[item.offer.decision || ''] || ''}</span></div>}
            <span className={`status-pill package-${item.status}`}>{packageStatusLabels[item.status]}</span>
          </div>
        </div>
        <div className="offer-tags">
          {item.validation_errors > 0 && <span className="tag tag-warn">{item.validation_errors}{' '}{t('errores de validación')}</span>}
          {item.pending_questions > 0 && <span className="tag tag-warn">{tf('{0} preguntas pendientes', item.pending_questions)}</span>}
          {item.can_approve && item.status === 'draft' && <span className="tag tag-tech">{t('Lista para aprobar')}</span>}
          {item.offer.source === 'pilot' && <span className="tag tag-muted">{t('Sandbox: sin página pública, se postula desde aquí')}</span>}
          {item.submission && <span className={`tag submission-${item.submission.state}`}>{t('Envío #')}{item.submission.id}: {submissionStateLabels[item.submission.state]}{item.submission.receipt_id ? ` · ${item.submission.receipt_id}` : ''}</span>}
        </div>
        <div className="row-actions">
          <button className="button-secondary offer-toggle" onClick={() => setOpen(open === item.id ? null : item.id)}>{open === item.id ? t('Cerrar') : t('Revisar y editar')}</button>
          {item.status === 'approved' && canSend(item) && open !== item.id && <button onClick={() => setSendingId(sendingId === item.id ? null : item.id)}>{sendingId === item.id ? t('Cerrar envío') : item.channel === 'pilot_ats' ? 'Enviar…' : t('Envío asistido…')}</button>}
        </div>
        {sendingId === item.id && open !== item.id && <SubmitPanel packageId={item.id} onSubmitted={load} />}
        {open === item.id && <PackageEditor item={item} onChange={update} onReload={load} />}
      </article>)}
    </section>
  </>;
}
