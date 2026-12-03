import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, PageHeader } from '../ui';
import { areaLabel, profileTypes, safeHref, responseError, Offer, decisionLabels, dimensionLabels, DiscoveryRun, modalityLabels, seniorityLevels, CompanySource, atsLabels, sourceLabel } from '../shared';

export function SourcesManager({ onChanged }: { onChanged: () => void }) {
  const [sources, setSources] = React.useState<CompanySource[]>([]);
  const [company, setCompany] = React.useState(''); const [ats, setAts] = React.useState('lever'); const [board, setBoard] = React.useState('');
  const emptyManual = { url: '', title: '', company: '', source_portal: 'LinkedIn', remote_modality: '', seniority: '', countries: 'Chile', requirements: '' };
  const [manual, setManual] = React.useState(emptyManual);
  const [busy, setBusy] = React.useState(false); const [message, setMessage] = React.useState(''); const [error, setError] = React.useState('');
  async function load() { const r = await fetch('/api/sources', { cache: 'no-store' }); if (r.ok) setSources(await r.json()); }
  React.useEffect(() => { load(); }, []);
  async function run(action: () => Promise<Response>, fallback: string, ok: (body: any) => string) {
    setBusy(true); setError(''); setMessage('');
    try { const r = await action(); if (!r.ok) throw new Error(await responseError(r, fallback)); setMessage(ok(r.status === 204 ? null : await r.json())); await load(); onChanged(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : t(fallback)); }
    finally { setBusy(false); }
  }
  const json = { 'Content-Type': 'application/json' };
  function addSource(event: React.FormEvent) {
    event.preventDefault();
    run(() => fetch('/api/sources', { method: 'POST', headers: json, body: JSON.stringify({ company, ats, board }) }), 'No se pudo agregar la empresa.',
      (body) => { setCompany(''); setBoard(''); return tf('{0} agregada: {1} ofertas accesibles desde Chile en su tablero. Se leerá en la próxima búsqueda.', body.company, body.accessible_offers); });
  }
  function addManual(event: React.FormEvent) {
    event.preventDefault();
    const payload = { ...manual, company: manual.company || null, remote_modality: manual.remote_modality || null, seniority: manual.seniority || null,
      countries: manual.countries.split(',').map((c) => c.trim()).filter(Boolean) };
    run(() => fetch('/api/offers/manual', { method: 'POST', headers: json, body: JSON.stringify(payload) }), 'No se pudo registrar la oferta.',
      (body) => { setManual(emptyManual); return tf('Oferta registrada y evaluada: {0}.', body.evaluation ? tf('{0} puntos ({1})', body.evaluation.score, decisionLabels[body.evaluation.decision]) : t('sin evaluación')); });
  }
  const set = (key: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setManual((m) => ({ ...m, [key]: e.target.value }));

  return <div className="sources-manager">
    {message && <Alert tone="info">{message}</Alert>}{error && <Alert tone="error">{error}</Alert>}
    <h3>{t('Empresas seguidas')}</h3>
    <p className="muted">{t('Tableros públicos de empleo (Greenhouse, Lever, Ashby). Solo se guardan ofertas accesibles desde Chile y de tus perfiles.')}</p>
    {sources.map((s) => <div className="row" key={s.id}>
      <div><strong>{s.company}</strong><p>{atsLabels[s.ats]} · {s.board} · {s.last_run_at ? tf('última lectura {0}: {1}', new Date(s.last_run_at).toLocaleString(locale()), s.last_status === 'ok' ? tf('{0} ofertas relevantes', s.last_count) : tf('error ({0})', s.last_error || s.last_status)) : t('aún no leída')}</p></div>
      <div className="row-actions">
        <label className="check-label"><input type="checkbox" checked={s.enabled} disabled={busy} onChange={(e) => run(() => fetch(`/api/sources/${s.id}`, { method: 'PATCH', headers: json, body: JSON.stringify({ enabled: e.target.checked }) }), 'No se pudo actualizar.', () => `${s.company}: ${e.target.checked ? 'activada' : 'pausada'}.`)} />{t('Activa')}</label>
        <button className="button-danger" disabled={busy} onClick={() => window.confirm(tf('¿Dejar de seguir a {0}?', s.company)) && run(() => fetch(`/api/sources/${s.id}`, { method: 'DELETE' }), 'No se pudo eliminar.', () => tf('{0} eliminada de tus fuentes.', s.company))}>{t('Quitar')}</button>
      </div>
    </div>)}
    <form className="form-grid compact-grid" onSubmit={addSource}>
      <label>{t('Empresa')}<input required maxLength={200} value={company} onChange={(e) => setCompany(e.target.value)} placeholder={t('Ej.: Fintual')} /></label>
      <label>{t('Sistema (ATS)')}<select value={ats} onChange={(e) => setAts(e.target.value)}>{Object.entries(atsLabels).map(([v, l]) => <option value={v} key={v}>{l}</option>)}</select></label>
      <label className="wide">{t('Identificador del tablero')}<input required pattern="[A-Za-z0-9][A-Za-z0-9._\-]*" maxLength={100} value={board} onChange={(e) => setBoard(e.target.value)} placeholder={t('Lo que va en jobs.lever.co/ESTE, jobs.ashbyhq.com/ESTE o boards.greenhouse.io/ESTE')} /></label>
      <button disabled={busy}>{t('Seguir empresa')}</button>
    </form>
    <h3 className="package-subtitle">{t('Registrar oferta manual')}</h3>
    <p className="muted">Para portales sin acceso autorizado (LinkedIn, Laborum, Computrabajo…): pega el enlace y el texto de la oferta. El sistema no visita el enlace; evalúa y prepara la postulación igual que las demás.</p>
    <form className="form-grid compact-grid" onSubmit={addManual}>
      <label className="wide">{t('Enlace de la oferta (https)')}<input required type="url" pattern="https://.*" value={manual.url} onChange={set('url')} /></label>
      <label>{t('Cargo')}<input required minLength={3} maxLength={300} value={manual.title} onChange={set('title')} /></label>
      <label>{t('Empresa')}<input maxLength={200} value={manual.company} onChange={set('company')} /></label>
      <label>{t('Portal')}<select value={manual.source_portal} onChange={set('source_portal')}>{['LinkedIn', 'Laborum', 'Computrabajo', 'Trabajando.com', 'Indeed', 'Empleos Públicos', 'Sitio de la empresa', 'Otro'].map((p) => <option key={p} value={p}>{t(p)}</option>)}</select></label>
      <label>{t('Modalidad')}<select value={manual.remote_modality} onChange={set('remote_modality')}><option value="">{t('No indicada')}</option>{['fully_remote', 'remote_local', 'hybrid', 'no_remote'].map((m) => <option value={m} key={m}>{modalityLabels[m]}</option>)}</select></label>
      <label>{t('Seniority')}<select value={manual.seniority} onChange={set('seniority')}><option value="">{t('Detectar del cargo')}</option>{seniorityLevels.map((l) => <option key={l}>{l}</option>)}</select></label>
      <label>{t('Países (separados por coma)')}<input maxLength={200} value={manual.countries} onChange={set('countries')} /></label>
      <label className="wide">{t('Texto completo de la oferta (requisitos, funciones, condiciones)')}<textarea required minLength={80} maxLength={30000} rows={8} value={manual.requirements} onChange={set('requirements')} /></label>
      <button disabled={busy}>{t('Registrar y evaluar')}</button>
    </form>
  </div>;
}

export function OffersPanel() {
  const [offers, setOffers] = React.useState<Offer[]>([]);
  const [runs, setRuns] = React.useState<DiscoveryRun[]>([]);
  const [filter, setFilter] = React.useState('');
  const [modality, setModality] = React.useState('');
  const [seniority, setSeniority] = React.useState('');
  const [decision, setDecision] = React.useState('');
  const [details, setDetails] = React.useState<number | null>(null);
  const [showSources, setShowSources] = React.useState(false);
  const [query, setQuery] = React.useState('');
  const [expanded, setExpanded] = React.useState<number | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState('');

  async function load() {
    const params = new URLSearchParams({ limit: '500' }); if (filter) params.set('profile_type', filter);
    const [offerResponse, runResponse] = await Promise.all([fetch(`/api/offers?${params}`, { cache: 'no-store' }), fetch('/api/offers/runs?limit=30', { cache: 'no-store' })]);
    if (!offerResponse.ok || !runResponse.ok) { setMessage(t('No se pudieron cargar las ofertas.')); return; }
    setOffers(await offerResponse.json()); setRuns(await runResponse.json());
  }
  React.useEffect(() => { load(); }, [filter]);

  async function discover() {
    setBusy(true); setMessage('');
    try {
      const response = await fetch('/api/offers/discover', { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo ejecutar la búsqueda.'));
      const result = await response.json();
      setMessage(result.status === 'skipped' ? result.reason : tf('Búsqueda terminada: {0} ofertas vistas, {1} nuevas.', result.offers_seen, result.offers_new));
      await load();
    } catch (cause) { setMessage(cause instanceof Error ? cause.message : t('No se pudo ejecutar la búsqueda.')); }
    finally { setBusy(false); }
  }

  async function reevaluate() {
    setBusy(true); setMessage('');
    try {
      const response = await fetch('/api/evaluations/run', { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo evaluar.'));
      const result = await response.json();
      setMessage(tf('Evaluación actualizada: {0} aptas, {1} por revisar, {2} no cumplen.', result.apta, result.revisar, result.no_cumple));
      await load();
    } catch (cause) { setMessage(cause instanceof Error ? cause.message : t('No se pudo evaluar.')); }
    finally { setBusy(false); }
  }
  async function prepare(offer: Offer) {
    let force = false;
    if (offer.evaluation?.decision === 'no_cumple') {
      if (!window.confirm(tf('Esta oferta tiene requisitos excluyentes:\n\n{0}\n\n¿Preparar la postulación de todos modos?', offer.evaluation.exclusions.join('\n')))) return;
      force = true;
    }
    setBusy(true); setMessage('');
    try {
      const response = await fetch(`/api/packages/prepare/${offer.id}?force=${force}`, { method: 'POST' });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo preparar la postulación.'));
      const result = await response.json();
      setMessage(tf('Postulación preparada para «{0}». Revísala en la pestaña Bandeja ({1} preguntas pendientes, {2} errores de validación).', offer.title, result.pending_questions, result.validation_errors));
    } catch (cause) { setMessage(cause instanceof Error ? cause.message : t('No se pudo preparar la postulación.')); }
    finally { setBusy(false); }
  }
  async function review(offerId: number, verdict: string | null) {
    const response = await fetch(`/api/evaluations/${offerId}/review`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ verdict }) });
    if (!response.ok) { setMessage(await responseError(response, 'No se pudo guardar la revisión.')); return; }
    setOffers((current) => current.map((offer) => offer.id === offerId && offer.evaluation ? { ...offer, evaluation: { ...offer.evaluation, user_verdict: verdict } } : offer));
  }

  const text = query.trim().toLowerCase();
  const visible = offers.filter((offer) => (!modality || offer.remote_modality === modality || (modality === 'any_remote' && offer.remote))
    && (!seniority || offer.seniority === seniority)
    && (!decision || offer.evaluation?.decision === decision)
    && (!text || `${offer.title} ${offer.company} ${offer.tags.join(' ')}`.toLowerCase().includes(text)));
  const lastRun = runs.find((run) => run.source === 'getonbrd');

  return <>
    <section className="stats">
      <article><small>{t('OFERTAS VIGENTES')}</small><strong>{offers.length}</strong></article>
      <article><small>{t('ÚLTIMA BÚSQUEDA')}</small><strong className="email">{lastRun ? tf('{0} · {1} nuevas', new Date(lastRun.started_at).toLocaleString(locale()), lastRun.offers_new) : t('Aún no se ejecuta')}</strong></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Ofertas encontradas')}</h2><p className="muted">Fuentes: Get on Board, tableros públicos de empresas y ofertas que registras tú. De Trainee a Senior; se actualiza cada 12 horas.</p></div>
        <div className="row-actions"><button className="button-secondary" onClick={() => setShowSources(!showSources)}>{showSources ? t('Ocultar fuentes') : t('Fuentes y oferta manual')}</button><button className="button-secondary" disabled={busy} onClick={reevaluate}>{t('Reevaluar')}</button><button disabled={busy} onClick={discover}>{busy ? t('Procesando…') : t('Buscar ahora')}</button></div></div>
      {message && <Alert tone="info">{message}</Alert>}
      {showSources && <SourcesManager onChanged={load} />}
      {lastRun?.error && <Alert tone="warning">{t('Consultas con error en la última búsqueda:')}{' '}{lastRun.error}</Alert>}
      <div className="form-grid compact-grid offer-filters">
        <label>{t('Área')}<select value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">{t('Todos')}</option>{profileTypes.map(([value, label]) => <option value={value} key={value}>{t(label)}</option>)}</select></label>
        <label>{t('Modalidad')}<select value={modality} onChange={(e) => setModality(e.target.value)}><option value="">{t('Todas')}</option><option value="any_remote">{t('Cualquier remoto')}</option>{Object.entries(modalityLabels).map(([value, label]) => <option value={value} key={value}>{t(label)}</option>)}</select></label>
        <label>{t('Compatibilidad')}<select value={decision} onChange={(e) => setDecision(e.target.value)}><option value="">{t('Todas')}</option>{Object.entries(decisionLabels).map(([value, label]) => <option value={value} key={value}>{t(label)}</option>)}</select></label>
        <label>{t('Seniority')}<select value={seniority} onChange={(e) => setSeniority(e.target.value)}><option value="">{t('Trainee a Senior')}</option>{seniorityLevels.map((level) => <option value={level} key={level}>{level}</option>)}</select></label>
        <label className="wide">{t('Buscar')}<input placeholder={t('Cargo, empresa o tecnología')} value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      </div>
      <p className="muted offer-count">{tf('{0} ofertas', visible.length)}</p>
      {visible.length === 0 ? <p className="empty-state">{t('No hay ofertas con estos filtros.')}</p> : visible.map((offer) => <article className="offer-card" key={offer.id}>
        <div className="offer-head">
          <div><h3><a href={safeHref(offer.url)} target="_blank" rel="noopener noreferrer">{offer.title}</a></h3>
            <p className="muted">{offer.company || t('Empresa no indicada')} · {[offer.city, offer.countries.length > 3 ? tf('{0} países', offer.countries.length) : offer.countries.join(', ')].filter(Boolean).join(', ') || t('Ubicación no indicada')}
              {offer.published_at ? tf(' · Publicada {0}', new Date(offer.published_at).toLocaleDateString(locale())) : ''}{offer.expires_at ? tf(' · Vence {0}', new Date(offer.expires_at).toLocaleDateString(locale())) : ''}</p></div>
          <div className="offer-side">
            {offer.evaluation && <div className={`score score-${offer.evaluation.decision}`}><strong>{offer.evaluation.score}</strong><span>{decisionLabels[offer.evaluation.decision]}</span></div>}
            {(offer.min_salary || offer.max_salary) && <span className="status-pill">{[offer.min_salary, offer.max_salary].filter(Boolean).map((n) => n!.toLocaleString(locale())).join(' – ')} {offer.salary_currency || ''}{t('/mes')}</span>}
          </div>
        </div>
        {offer.evaluation && <div className="evaluation">
          <div className="dimensions">{dimensionLabels.map(([key, label, weight]) => <div className="dimension" key={key} title={tf('Peso {0}%', weight)}>
            <span>{label}</span><div className="bar"><i style={{ width: `${offer.evaluation!.dimension_scores[key] ?? 0}%` }} /></div><b>{offer.evaluation!.dimension_scores[key] ?? 0}</b></div>)}</div>
          {offer.evaluation.exclusions.map((item) => <p className="eval-line eval-exclusion" key={item}>✕ {item}</p>)}
          {offer.evaluation.pending.map((item) => <p className="eval-line eval-pending" key={item}>? {item}</p>)}
          <div className="row-actions eval-actions">
            <span className="muted">{t('Área sugerida:')}{' '}{areaLabel(offer.evaluation!.profile_type)}</span>
            <button className="button-secondary" onClick={() => setDetails(details === offer.id ? null : offer.id)}>{details === offer.id ? t('Ocultar razones') : t('Ver razones')}</button>
            <button disabled={busy} onClick={() => prepare(offer)}>{t('Preparar postulación')}</button>
            <button className={offer.evaluation.user_verdict === 'relevant' ? '' : 'button-secondary'} onClick={() => review(offer.id, offer.evaluation!.user_verdict === 'relevant' ? null : 'relevant')}>{t('Relevante')}</button>
            <button className={offer.evaluation.user_verdict === 'not_relevant' ? 'button-danger-solid' : 'button-danger'} onClick={() => review(offer.id, offer.evaluation!.user_verdict === 'not_relevant' ? null : 'not_relevant')}>{t('Falso positivo')}</button>
          </div>
          {details === offer.id && <ul className="eval-reasons">{offer.evaluation.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
        </div>}
        <div className="offer-tags">
          <span className="tag tag-muted">{sourceLabel(offer.source)}</span>
          {offer.remote_modality && <span className="tag">{modalityLabels[offer.remote_modality] || offer.remote_modality}</span>}
          {offer.seniority && <span className="tag">{offer.seniority}</span>}
          {offer.employment_type && <span className="tag tag-muted">{offer.employment_type}</span>}
          {offer.profile_types.map((type) => <span className="tag tag-muted" key={type}>{areaLabel(type)}</span>)}
          {offer.tags.slice(0, 8).map((tag) => <span className="tag tag-tech" key={tag}>{tag}</span>)}{offer.tags.length > 8 && <span className="tag tag-muted">+{offer.tags.length - 8}</span>}
          {offer.missing_fields.length > 0 && <span className="tag tag-warn">{t('Faltan:')}{' '}{offer.missing_fields.join(', ')}</span>}
        </div>
        {offer.requirements && <><button className="button-secondary offer-toggle" onClick={() => setExpanded(expanded === offer.id ? null : offer.id)}>{expanded === offer.id ? t('Ocultar requisitos') : t('Ver requisitos')}</button>
          {expanded === offer.id && <pre className="offer-text">{offer.requirements}</pre>}</>}
      </article>)}
    </section>
  </>;
}
