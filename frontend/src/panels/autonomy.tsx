import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, PageHeader } from '../ui';
import { profileTypes, safeHref, responseError, modalityLabels, seniorityLevels, PolicyReason, PolicyConfigView, AutonomyOverview, PolicyDecisionView, PolicyVersionView, modeInfo, outcomeLabels, weekdayLabels, lines } from '../shared';

export function ReasonList({ reasons, onlyFailed = false }: { reasons: PolicyReason[]; onlyFailed?: boolean }) {
  return <ul className="reason-list">{reasons.filter((r) => !onlyFailed || !r.ok).map((r, i) =>
    <li key={i} className={r.ok ? 'reason-ok' : `reason-${r.kind}`}><b>{r.ok ? '✓' : r.kind === 'defer' ? '⏸' : r.kind === 'human' ? '?' : '✕'} {t(r.rule)}:</b> {r.detail}</li>)}</ul>;
}

export function CheckGroup({ options, value, onChange }: { options: [string, string][]; value: string[]; onChange: (v: string[]) => void }) {
  return <div className="check-group">{options.map(([key, label]) => <label className="check-label" key={key}>
    <input type="checkbox" checked={value.includes(key)} onChange={(e) => onChange(e.target.checked ? [...value, key] : value.filter((v) => v !== key))} />{label}</label>)}</div>;
}

export function PolicyEditor({ overview, onSaved }: { overview: AutonomyOverview; onSaved: () => void }) {
  const [config, setConfig] = React.useState<PolicyConfigView>(overview.policy.config);
  const [note, setNote] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [newQuestion, setNewQuestion] = React.useState('');
  React.useEffect(() => setConfig(overview.policy.config), [overview.policy.version]);
  const set = <K extends keyof PolicyConfigView>(key: K, value: PolicyConfigView[K]) => setConfig((c) => ({ ...c, [key]: value }));
  const dirty = JSON.stringify(config) !== JSON.stringify(overview.policy.config);
  async function save() {
    let confirmAutonomous = false;
    if (config.mode === 'autonomous' && overview.policy.config.mode !== 'autonomous') {
      if (!window.confirm(t('Autorizas que el sistema apruebe y envíe postulaciones por sí solo, dentro de esta política y solo por canales que lo permitan. Puedes detenerlo en cualquier momento. ¿Continuar?'))) return;
      confirmAutonomous = true;
    }
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/autonomy/policy', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ config, note: note || null, confirm_autonomous: confirmAutonomous }) });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo guardar la política.'));
      setNote(''); onSaved();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo guardar la política.')); }
    finally { setBusy(false); }
  }
  const unusedConsents = overview.known_consents.filter((c) => !config.standing_consents.includes(c));
  const unusedQuestions = overview.known_questions.filter((q) => !config.standard_answers.some((a) => a.question === q));
  return <section className="panel">
    <div className="section-heading"><div><h2>{t('Política · versión')}{' '}{overview.policy.version}</h2>
      <p className="muted">{t('Cada cambio crea una versión nueva y cada decisión registra la versión con la que se tomó.')}</p></div></div>
    <div className="mode-picker">{Object.entries(modeInfo).map(([key, [label, text]]) => <label key={key} className={config.mode === key ? 'mode-option active' : 'mode-option'}>
      <input type="radio" name="mode" checked={config.mode === key} onChange={() => set('mode', key as PolicyConfigView['mode'])} /><b>{label}</b><span className="muted">{text}</span></label>)}</div>

    <h3 className="package-subtitle">{t('Compatibilidad')}</h3>
    <div className="form-grid">
      <label>{t('Puntaje mínimo')}<input type="number" min={50} max={100} value={config.min_score} onChange={(e) => set('min_score', Number(e.target.value))} /></label>
      <div><span className="field-label">{t('Decisiones aceptadas')}</span><CheckGroup options={[['apta', 'Apta'], ['revisar', 'Revisar']]} value={config.decisions} onChange={(v) => set('decisions', v)} /></div>
      <div><span className="field-label">{t('Áreas')}</span><CheckGroup options={profileTypes.map(([k, l]) => [k, t(l)] as [string, string])} value={config.profile_types} onChange={(v) => set('profile_types', v)} /></div>
      <div><span className="field-label">{t('Seniority')}</span><CheckGroup options={seniorityLevels.map((s) => [s, s])} value={config.seniorities} onChange={(v) => set('seniorities', v)} /></div>
    </div>
    <h3 className="package-subtitle">{t('Ubicación, modalidad y renta')}</h3>
    <div className="form-grid">
      <div className="wide"><span className="field-label">{t('Modalidades')}</span><CheckGroup options={Object.entries(modalityLabels).filter(([k]) => k !== 'remote')} value={config.modalities} onChange={(v) => set('modalities', v)} /></div>
      <label>{t('Países (uno por línea)')}<textarea rows={2} value={config.countries.join('\n')} onChange={(e) => set('countries', lines(e.target.value))} /></label>
      <label>{t('Ciudades para híbrido/presencial (vacío = cualquiera)')}<textarea rows={2} value={config.cities.join('\n')} onChange={(e) => set('cities', lines(e.target.value))} /></label>
      <label>{t('Renta mínima mensual')}<input type="number" min={0} value={config.min_salary ?? ''} placeholder={t('Sin mínimo')} onChange={(e) => set('min_salary', e.target.value ? Number(e.target.value) : null)} /></label>
      <label>{t('Moneda')}<input maxLength={3} value={config.salary_currency} onChange={(e) => set('salary_currency', e.target.value.toUpperCase())} /></label>
      <label>{t('Si la oferta no informa renta')}<select value={config.unknown_salary} onChange={(e) => set('unknown_salary', e.target.value as 'allow' | 'human')}><option value="allow">{t('Permitir')}</option><option value="human">{t('Pedir mi decisión')}</option></select></label>
      <label>{t('Empresas excluidas (una por línea)')}<textarea rows={2} value={config.exclude_companies.join('\n')} onChange={(e) => set('exclude_companies', lines(e.target.value))} /></label>
      <label className="wide">{t('Palabras excluidas en cargo o requisitos (una por línea)')}<textarea rows={2} value={config.exclude_keywords.join('\n')} onChange={(e) => set('exclude_keywords', lines(e.target.value))} /></label>
    </div>
    <h3 className="package-subtitle">{t('Límites, horario y parada')}</h3>
    <div className="form-grid">
      <label>{t('Máximo diario (tope global')}{' '}{overview.global_daily_cap})<input type="number" min={1} max={overview.global_daily_cap} value={config.daily_limit} onChange={(e) => set('daily_limit', Number(e.target.value))} /></label>
      <label>{t('Máximo por hora')}<input type="number" min={1} max={20} value={config.hourly_limit} onChange={(e) => set('hourly_limit', Number(e.target.value))} /></label>
      <label>{t('Minutos mínimos entre envíos')}<input type="number" min={0} max={1440} value={config.min_interval_minutes} onChange={(e) => set('min_interval_minutes', Number(e.target.value))} /></label>
      <label>{t('Detener tras fallos seguidos')}<input type="number" min={1} max={10} value={config.max_consecutive_failures} onChange={(e) => set('max_consecutive_failures', Number(e.target.value))} /></label>
      <label>{t('Desde')}<input type="time" value={config.window.start} onChange={(e) => set('window', { ...config.window, start: e.target.value })} /></label>
      <label>{t('Hasta')}<input type="time" value={config.window.end} onChange={(e) => set('window', { ...config.window, end: e.target.value })} /></label>
      <div className="wide"><span className="field-label">{t('Días')}</span><CheckGroup options={weekdayLabels.map((d, i) => [String(i), d])} value={config.window.weekdays.map(String)} onChange={(v) => set('window', { ...config.window, weekdays: v.map(Number).sort() })} /></div>
    </div>
    <h3 className="package-subtitle">{t('Consentimientos permanentes')}</h3>
    <p className="muted">{t('Solo se marcan automáticamente los consentimientos cuyo texto coincide exactamente con uno de esta lista. Cualquier texto distinto vuelve a pedir tu decisión.')}</p>
    {config.standing_consents.map((c) => <div className="row-actions consent-row" key={c}><span>{c}</span><button className="button-secondary button-small" onClick={() => set('standing_consents', config.standing_consents.filter((x) => x !== c))}>{t('Quitar')}</button></div>)}
    {unusedConsents.length > 0 && <select value="" onChange={(e) => e.target.value && set('standing_consents', [...config.standing_consents, e.target.value])}>
      <option value="">{t('Agregar un consentimiento que ya otorgaste…')}</option>{unusedConsents.map((c) => <option key={c} value={c}>{c}</option>)}</select>}
    <h3 className="package-subtitle">{t('Respuestas estándar')}</h3>
    <p className="muted">{t('Se usan solo para preguntas con exactamente el mismo texto. Escribe')}{' '}{'{empresa}'}{' '}{t('en la pregunta y en la respuesta para que sirva a cualquier empresa (por ejemplo «¿Por qué te interesa trabajar en')}{' '}{'{empresa}'}{t('?»). Revísalas: el sistema las enviará tal cual.')}</p>
    {config.standard_answers.map((a, i) => <label className="wide package-answer" key={a.question}><span>{a.question} <button className="button-secondary button-small" onClick={() => set('standard_answers', config.standard_answers.filter((_, j) => j !== i))}>{t('Quitar')}</button></span>
      <textarea rows={2} value={a.answer} onChange={(e) => set('standard_answers', config.standard_answers.map((x, j) => j === i ? { ...x, answer: e.target.value } : x))} /></label>)}
    <div className="row-actions">
      <select value={newQuestion} onChange={(e) => setNewQuestion(e.target.value)}><option value="">{t('Agregar una pregunta frecuente…')}</option>{unusedQuestions.map((q) => <option key={q} value={q}>{q}</option>)}</select>
      <button className="button-secondary" disabled={!newQuestion} onClick={() => { set('standard_answers', [...config.standard_answers, { question: newQuestion, answer: '' }]); setNewQuestion(''); }}>{t('Agregar')}</button>
    </div>
    {error && <Alert tone="error">{error}</Alert>}
    <div className="row-actions package-actions">
      <input className="note-input" maxLength={500} placeholder={t('Motivo del cambio (opcional)')} value={note} onChange={(e) => setNote(e.target.value)} />
      <button className="button-secondary" disabled={!dirty || busy} onClick={() => setConfig(overview.policy.config)}>{t('Descartar cambios')}</button>
      <button disabled={!dirty || busy || config.standard_answers.some((a) => !a.answer.trim())} onClick={save}>{busy ? t('Guardando…') : t('Guardar nueva versión')}</button>
    </div>
  </section>;
}

export function AutonomyPanel() {
  const [overview, setOverview] = React.useState<AutonomyOverview | null>(null);
  const [queue, setQueue] = React.useState<PolicyDecisionView[]>([]);
  const [decisions, setDecisions] = React.useState<PolicyDecisionView[]>([]);
  const [versions, setVersions] = React.useState<PolicyVersionView[]>([]);
  const [filter, setFilter] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');
  async function load() {
    const [o, q, d, v] = await Promise.all([fetch('/api/autonomy', { cache: 'no-store' }), fetch('/api/autonomy/queue', { cache: 'no-store' }),
      fetch(`/api/autonomy/decisions?limit=100${filter ? `&outcome=${filter}` : ''}`, { cache: 'no-store' }), fetch('/api/autonomy/policy/versions', { cache: 'no-store' })]);
    if (!o.ok) { setError(await responseError(o, 'No se pudo cargar la autonomía.')); return; }
    setOverview(await o.json());
    if (q.ok) setQueue(await q.json()); if (d.ok) setDecisions(await d.json()); if (v.ok) setVersions(await v.json());
  }
  React.useEffect(() => { load(); }, [filter]);
  async function post(path: string, body?: object) {
    setBusy(true); setError(''); setNotice('');
    try {
      const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo completar la acción.'));
      return await response.json();
    } catch (cause) { setError(cause instanceof Error ? cause.message : t('No se pudo completar la acción.')); return null; }
    finally { setBusy(false); await load(); }
  }
  async function stop() {
    const reason = window.prompt(t('Se detendrán todos los envíos (manuales y automáticos) y los reintentos. Motivo:'), t('Detenido por ti'));
    if (reason !== null) await post('/api/autonomy/pause', { reason: reason || t('Detenido por ti') });
  }
  async function runNow() {
    const result = await post('/api/autonomy/run');
    if (result) setNotice(result.status === 'manual' ? t('La política está en modo manual: no se ejecutó nada.') : result.status === 'paused' ? t('La parada de emergencia está activa.')
      : tf('Pasada: {0} ofertas evaluadas', result.evaluated ?? 0) + (result.submitted ? tf(', envío #{0} realizado', result.submitted) : '') + (result.status === 'deferred' ? t('; en espera por horario o límites') : '') + '.');
  }
  if (!overview) return <section className="panel">{error ? <Alert tone="error">{error}</Alert> : <p className="muted">{t('Cargando…')}</p>}</section>;
  const { state, policy } = overview;
  const summary = state.last_run_summary;
  return <>
    {state.paused && <section className="panel stop-banner"><div><h2>{t('Envíos detenidos')}</h2><p>{state.paused_reason} · {state.paused_by === 'system' ? t('detenido automáticamente') : t('detenido por ti')} {state.paused_at ? new Date(state.paused_at).toLocaleString(locale()) : ''}</p>
      <p className="muted">{t('No sale ningún envío, manual ni automático, y los reintentos esperan. Las consultas de estado siguen funcionando.')}</p></div>
      <button disabled={busy} onClick={() => window.confirm(t('¿Reanudar los envíos? Se reinicia el contador de fallos.')) && post('/api/autonomy/resume')}>{t('Reanudar')}</button></section>}
    <section className="stats">
      <article><small>{t('MODO')}</small><strong>{modeInfo[policy.config.mode][0]}</strong></article>
      <article><small>{t('HOY')}</small><strong>{overview.usage}/{Math.min(policy.config.daily_limit, overview.global_daily_cap)}</strong></article>
      <article><small>{t('REQUIERE TU DECISIÓN')}</small><strong>{queue.length}</strong></article>
      <article><small>{t('FALLOS SEGUIDOS')}</small><strong>{state.consecutive_failures}/{policy.config.max_consecutive_failures}</strong></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Autonomía controlada')}</h2><p className="muted">{modeInfo[policy.config.mode][1]}</p>
        <p className="muted">{t('Última pasada:')}{' '}{state.last_run_at ? `${new Date(state.last_run_at).toLocaleString(locale())} · ${summary?.status ?? ''}${summary?.submitted ? ` · envío #${summary.submitted}` : ''}` : 'nunca'}{' '}{t('· se ejecuta cada 10 minutos.')}</p></div>
        <div className="row-actions"><button className="button-secondary" disabled={busy} onClick={runNow}>{t('Ejecutar pasada ahora')}</button>
          {!state.paused && <button className="button-danger" disabled={busy} onClick={stop}>{t('Detener todos los envíos')}</button>}</div></div>
      {notice && <Alert tone="info">{notice}</Alert>}{error && <Alert tone="error">{error}</Alert>}
      <h3 className="package-subtitle">{t('Horario y límites ahora')}</h3><ReasonList reasons={overview.limits} />
    </section>
    <section className="panel"><h2>{t('Requiere tu decisión')}</h2><p className="muted">{t('Ofertas que cumplen lo esencial pero necesitan algo que solo tú puedes decidir: un canal sin envío automático, una respuesta o un consentimiento.')}</p>
      {queue.length === 0 ? <p className="empty-state">{t('Nada pendiente.')}</p> : queue.map((d) => <article className="offer-card" key={d.id}>
        <div className="offer-head"><div><h3>{d.offer?.source === 'pilot' ? d.offer?.title : <a href={safeHref(d.offer?.url)} target="_blank" rel="noopener noreferrer">{d.offer?.title} ↗</a>}</h3>
          <p className="muted">{d.offer?.company}{' '}{t('· política v')}{d.policy_version} · {new Date(d.created_at).toLocaleString(locale())}</p></div></div>
        <ReasonList reasons={d.reasons} onlyFailed />
        <p className="muted">{d.package_id ? t('La postulación está preparada en la Bandeja.') : t('Prepárala desde Ofertas.')}</p>
      </article>)}</section>
    <PolicyEditor overview={overview} onSaved={load} />
    <section className="panel"><div className="section-heading"><div><h2>{t('Decisiones registradas')}</h2><p className="muted">{t('Cada evaluación de la política con todas sus reglas. No se pueden modificar ni borrar.')}</p></div>
      <label>{t('Resultado')}<select value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">{t('Todos')}</option>{Object.entries(outcomeLabels).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label></div>
      {decisions.length === 0 ? <p className="empty-state">{t('Sin decisiones todavía.')}</p> : decisions.map((d) => <details className="decision" key={d.id}>
        <summary><span className={`tag outcome-${d.outcome}`}>{outcomeLabels[d.outcome]}</span> <b>{d.offer?.title}</b> <span className="muted">· {d.offer?.company} · v{d.policy_version} · {modeInfo[d.mode]?.[0]} · {new Date(d.created_at).toLocaleString(locale())}</span></summary>
        <ReasonList reasons={d.reasons} /></details>)}</section>
    <section className="panel"><h2>{t('Versiones de la política')}</h2>
      <ol className="timeline">{versions.map((v) => <li key={v.version}><b>v{v.version} · {modeInfo[v.mode]?.[0]}</b> <span className="muted">· {new Date(v.created_at).toLocaleString(locale())} · {v.actor === 'user' ? t('tú') : 'sistema'}</span>
        {v.note && <p>{v.note}</p>}{v.changed.length > 0 && <p className="muted">{t('Cambió:')}{' '}{v.changed.join(', ')}</p>}</li>)}</ol></section>
  </>;
}
