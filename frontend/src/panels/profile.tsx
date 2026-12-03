import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState } from '../ui';
import { CV, emptyProfile, ExperienceDraft, ExtractionReview, Profile, profilePayload, areaLabel, profileTypes, responseError, SkillDraft } from '../shared';

function createReview(cvId: number, language: 'es' | 'en', type: string, extraction: any): ExtractionReview {
  const candidate = extraction.profile_candidates || {};
  return {
    cvId, language, profileType: type, extraction,
    profile: {
      full_name: candidate.full_name || '', email: candidate.email || '', phone: candidate.phone || '',
      linkedin_url: candidate.linkedin_url || '', github_url: candidate.github_url || '',
      portfolio_url: '', professional_summary: candidate.professional_summary || '',
    },
    experiences: (extraction.experiences || []).map((item: any) => ({
      include: true, company: '', position: language === 'es' ? item.role_or_company || '' : null,
      position_en: language === 'en' ? item.role_or_company || '' : null,
      description: language === 'es' ? item.description_candidate || '' : null,
      description_en: language === 'en' ? item.description_candidate || '' : null,
      start_date: item.start_date || '', end_date: item.end_date || null, is_current: Boolean(item.is_current),
      location: null, profile_types: [type], source_excerpt: item.source_line || null,
    })),
    skills: (extraction.skills || []).map((name: string) => ({ include: true, name, category: 'technical', proficiency: null, profile_types: [type] })),
    education: [...(extraction.education_candidates || [])], certifications: [...(extraction.certification_candidates || [])],
  };
}

function download(blob: Blob, name: string) {
  const link = document.createElement('a'); link.href = URL.createObjectURL(blob);
  link.download = name; link.click(); URL.revokeObjectURL(link.href);
}

export function ProfilePanel() {
  const [profile, setProfile] = React.useState<Profile>(emptyProfile);
  const [profileExists, setProfileExists] = React.useState(false);
  const [cvs, setCvs] = React.useState<CV[]>([]);
  const [experiences, setExperiences] = React.useState<any[]>([]);
  const [skills, setSkills] = React.useState<any[]>([]);
  const [pendingEvidence, setPendingEvidence] = React.useState<any[]>([]);
  const [review, setReview] = React.useState<ExtractionReview | null>(null);
  const [profileType, setProfileType] = React.useState('software_developer');
  const [cvLanguage, setCvLanguage] = React.useState<'es' | 'en'>('es');
  const [cvVersion, setCvVersion] = React.useState('1.0');
  const [cvFile, setCvFile] = React.useState<File | null>(null);
  const [generateType, setGenerateType] = React.useState('software_developer');
  const [generateLanguage, setGenerateLanguage] = React.useState<'es' | 'en'>('es');
  const [generateVersion, setGenerateVersion] = React.useState('1.0');
  const [factCompany, setFactCompany] = React.useState('');
  const [factPosition, setFactPosition] = React.useState('');
  const [factDescription, setFactDescription] = React.useState('');
  const [factStartDate, setFactStartDate] = React.useState('');
  const [factSkill, setFactSkill] = React.useState('');
  const [factEvidence, setFactEvidence] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState('');
  const [notice, setNotice] = React.useState('');

  async function loadAll() {
    const [profileResponse, cvResponse, experienceResponse, skillResponse, evidenceResponse] = await Promise.all([
      fetch('/api/profile', { cache: 'no-store' }), fetch('/api/cvs', { cache: 'no-store' }), fetch('/api/profile/experiences', { cache: 'no-store' }),
      fetch('/api/profile/skills', { cache: 'no-store' }), fetch('/api/profile/evidence?status=pending', { cache: 'no-store' }),
    ]);
    const nextProfile = profileResponse.status === 404 ? null : profileResponse.ok ? await profileResponse.json() : null;
    if (!profileResponse.ok && profileResponse.status !== 404) throw new Error(await responseError(profileResponse, 'No se pudo cargar el perfil.'));
    if (!cvResponse.ok || !experienceResponse.ok || !skillResponse.ok || !evidenceResponse.ok) throw new Error(t('No se pudieron cargar los datos del perfil.'));
    setProfileExists(Boolean(nextProfile));
    setProfile(nextProfile ? { ...emptyProfile, ...nextProfile } : emptyProfile);
    setCvs(await cvResponse.json()); setExperiences(await experienceResponse.json());
    setSkills(await skillResponse.json()); setPendingEvidence(await evidenceResponse.json());
  }
  React.useEffect(() => { loadAll().catch((cause: Error) => setError(cause.message)); }, []);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true); setError(''); setNotice('');
    try { await action(); } catch (cause) { setError(cause instanceof Error ? cause.message : t(fallback)); } finally { setBusy(false); }
  }
  const updateProfile = (key: keyof Profile, value: string) => setProfile((current) => ({ ...current, [key]: value }));

  const saveProfile = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); run(async () => {
    const response = await fetch('/api/profile', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(profilePayload(profile)) });
    if (!response.ok) throw new Error(await responseError(response, 'No se pudo guardar el perfil.'));
    setProfileExists(true); setNotice(t('Perfil guardado en este equipo.')); await loadAll();
  }, 'No se pudo guardar el perfil.'); };

  const uploadCv = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault();
    if (!cvFile) { setError(t('Selecciona un archivo PDF o DOCX.')); return; }
    run(async () => {
      const form = new FormData(); form.append('file', cvFile);
      const params = new URLSearchParams({ profile_type: profileType, language: cvLanguage, version: cvVersion });
      const response = await fetch(`/api/cvs?${params}`, { method: 'POST', body: form });
      if (!response.ok) throw new Error(await responseError(response, 'No se pudo cargar el CV.'));
      const uploaded = await response.json();
      setCvFile(null);
      const applied = uploaded.auto_applied;
      if (applied) setNotice(tf('CV guardado e incorporado: {0} experiencias y {1} competencias nuevas. {2} evidencias verificadas desde el CV (puedes rechazar cualquiera).',
        applied.experiences_added, applied.skills_added, applied.evidence_pending_review));
      else { setNotice(t('CV guardado localmente. No se pudo incorporar automáticamente; revisa los candidatos extraídos.'));
        setReview(createReview(uploaded.id, uploaded.language, uploaded.profile_type, uploaded.extraction)); }
      await loadAll();
    }, 'No se pudo cargar el CV.');
  };

  async function reviewCv(cv: CV) {
    setError(''); setNotice('');
    const response = await fetch(`/api/cvs/${cv.id}/extraction`, { cache: 'no-store' });
    if (!response.ok) { setError(await responseError(response, 'No se pudo cargar la extracción.')); return; }
    const result = await response.json(); setReview(createReview(cv.id, cv.language, cv.profile_type, result.extraction));
  }
  const updateReviewProfile = (key: string, value: string) => setReview((c) => c ? { ...c, profile: { ...c.profile, [key]: value } } : c);
  const updateReviewExperience = (index: number, key: keyof ExperienceDraft, value: string | boolean | null) =>
    setReview((c) => c ? { ...c, experiences: c.experiences.map((item, i) => i === index ? { ...item, [key]: value } : item) } : c);
  const updateReviewSkill = (index: number, key: keyof SkillDraft, value: string | boolean) =>
    setReview((c) => c ? { ...c, skills: c.skills.map((item, i) => i === index ? { ...item, [key]: value } : item) } : c);

  const applyExtraction = () => { if (!review) return; run(async () => {
    const profileValues = Object.fromEntries(Object.entries(review.profile).map(([key, value]) => [key, value.trim() || null]));
    const payload = {
      profile: profileValues,
      experiences: review.experiences.filter((item) => item.include).map(({ include, ...item }) => item),
      skills: review.skills.filter((item) => item.include).map(({ include, ...item }) => item),
      education: review.education.filter((item) => item.trim()), certifications: review.certifications.filter((item) => item.trim()),
    };
    const response = await fetch(`/api/cvs/${review.cvId}/apply-extraction`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    if (!response.ok) throw new Error(await responseError(response, 'No se pudo incorporar la extracción.'));
    const result = await response.json(); setReview(null);
    setNotice(tf('Datos incorporados. {0} evidencias quedaron pendientes de tu validación.', result.evidence_pending_review));
    await loadAll();
  }, 'No se pudo incorporar la extracción.'); };

  async function reviewEvidence(id: number, status: 'verified' | 'rejected') {
    const response = await fetch(`/api/profile/evidence/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status }) });
    if (!response.ok) { setError(await responseError(response, 'No se pudo revisar la evidencia.')); return; }
    await loadAll();
  }

  const addManualExperience = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); run(async () => {
    const response = await fetch('/api/profile/experiences', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ company: factCompany, position: factPosition, description: factDescription, start_date: factStartDate, profile_types: [profileType] }) });
    if (!response.ok) throw new Error(await responseError(response, 'No se pudo guardar la experiencia.'));
    const item = await response.json();
    const evidence = await fetch(`/api/profile/experiences/${item.id}/evidence`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_type: 'manual', excerpt: factEvidence }) });
    if (!evidence.ok) throw new Error(await responseError(evidence, 'La experiencia se guardó, pero no se pudo registrar su evidencia.'));
    setFactCompany(''); setFactPosition(''); setFactDescription(''); setFactStartDate(''); setFactEvidence('');
    setNotice(t('Experiencia guardada; su evidencia quedó pendiente de revisión.')); await loadAll();
  }, 'No se pudo guardar la experiencia.'); };

  const addManualSkill = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); run(async () => {
    const response = await fetch('/api/profile/skills', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: factSkill, category: 'technical', profile_types: [profileType] }) });
    if (!response.ok) throw new Error(await responseError(response, 'No se pudo guardar la competencia.'));
    const item = await response.json();
    const evidence = await fetch(`/api/profile/skills/${item.id}/evidence`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_type: 'manual', excerpt: factEvidence }) });
    if (!evidence.ok) throw new Error(await responseError(evidence, 'La competencia se guardó, pero no se pudo registrar su evidencia.'));
    setFactSkill(''); setFactEvidence(''); setNotice(t('Competencia guardada; su evidencia quedó pendiente de revisión.')); await loadAll();
  }, 'No se pudo guardar la competencia.'); };

  async function downloadCv(cvId: number) {
    const response = await fetch(`/api/cvs/${cvId}/download`);
    if (!response.ok) { setError(t('No se pudo descargar el archivo.')); return; }
    download(await response.blob(), cvs.find((item) => item.id === cvId)?.original_filename || 'CV');
  }
  const generateCv = (event: React.FormEvent<HTMLFormElement>) => { event.preventDefault(); run(async () => {
    const response = await fetch('/api/profile/cvs/generate', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile_type: generateType, language: generateLanguage, version: generateVersion }) });
    if (!response.ok) throw new Error(await responseError(response, 'No se pudo generar el CV.'));
    download(await response.blob(), `CV-${generateType}-${generateLanguage}.docx`);
    setNotice(t('CV generado y guardado localmente.')); await loadAll();
  }, 'No se pudo generar el CV.'); };

  const extractionStatus = (cv: CV) => cv.extraction_status === 'pending_review' ? t('Revisión pendiente') : cv.extraction_status === 'reviewed' ? 'Revisado' : cv.document_kind === 'generated' ? 'Generado' : 'Sin extraer';
  return <>
    {error && <Alert tone="error" onClose={() => setError('')}>{error}</Alert>}
    {notice && <Alert tone="success" onClose={() => setNotice('')}>{notice}</Alert>}

    <section className="panel"><h2>{t('Cargar CV')}</h2><p className="muted">{t('Los archivos se procesan localmente. Al subir un CV se extraen y guardan solos el contacto, las experiencias, las competencias, los proyectos y la educación.')}</p>
      <form onSubmit={uploadCv} className="form-grid upload-form">
        <label>{t('Área del CV')}<select value={profileType} onChange={(e) => setProfileType(e.target.value)}>{profileTypes.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}</select></label>
        <label>{t('Idioma del documento')}<select value={cvLanguage} onChange={(e) => setCvLanguage(e.target.value as 'es' | 'en')}><option value="es">{t('Español')}</option><option value="en">{t('English')}</option></select></label>
        <label>{t('Versión')}<input required value={cvVersion} onChange={(e) => setCvVersion(e.target.value)} /></label>
        <label>{t('Archivo PDF o DOCX')}<input required type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" onChange={(e) => setCvFile(e.target.files?.[0] || null)} /></label>
        <button disabled={busy}>{busy ? t('Procesando…') : t('Cargar y extraer datos')}</button>
      </form></section>

    <section className="panel"><div className="section-heading"><div><h2>{t('Perfil profesional')}</h2><p className="muted">{t('Completa los datos que usarás en tus CV.')}</p></div>
      <span className={profileExists ? 'status-pill package-approved' : 'status-pill'}>{profileExists ? t('Guardado localmente') : t('Aún no configurado')}</span></div>
      <form onSubmit={saveProfile} className="form-grid">
        <label>{t('Nombre completo')}<input value={profile.full_name} onChange={(e) => updateProfile('full_name', e.target.value)} /></label>
        <label>{t('Correo')}<input type="email" value={profile.email} onChange={(e) => updateProfile('email', e.target.value)} /></label>
        <label>{t('Teléfono')}<input value={profile.phone} onChange={(e) => updateProfile('phone', e.target.value)} /></label>
        <label>{t('País / ubicación')}<input value={profile.location_country} onChange={(e) => updateProfile('location_country', e.target.value)} /></label>
        <label>{t('LinkedIn')}<input type="url" value={profile.linkedin_url} onChange={(e) => updateProfile('linkedin_url', e.target.value)} /></label>
        <label>{t('GitHub')}<input type="url" value={profile.github_url} onChange={(e) => updateProfile('github_url', e.target.value)} /></label>
        <label className="wide">{t('Portafolio')}<input type="url" value={profile.portfolio_url} onChange={(e) => updateProfile('portfolio_url', e.target.value)} /></label>
        <label>{t('Cargo profesional (español)')}<input value={profile.professional_title} onChange={(e) => updateProfile('professional_title', e.target.value)} /></label>
        <label>{t('Cargo profesional (inglés)')}<input value={profile.professional_title_en} onChange={(e) => updateProfile('professional_title_en', e.target.value)} /></label>
        <label>{t('Resumen profesional (español)')}<textarea rows={4} value={profile.professional_summary} onChange={(e) => updateProfile('professional_summary', e.target.value)} /></label>
        <label>{t('Resumen profesional (inglés)')}<textarea rows={4} value={profile.professional_summary_en} onChange={(e) => updateProfile('professional_summary_en', e.target.value)} /></label>
        <label className="wide">{t('Disponibilidad')}<input value={profile.availability} onChange={(e) => updateProfile('availability', e.target.value)} /></label>
        <button disabled={busy}>{busy ? t('Guardando…') : t('Guardar perfil')}</button>
      </form>
    </section>

    <section className="panel"><div className="section-heading"><div><h2>{t('Tus CV')}</h2><p className="muted">{t('Un CV por perfil laboral, con origen y revisión trazables.')}</p></div>
      <span className="status-pill">{tf('{0} archivos fuente', cvs.filter((cv) => cv.document_kind !== 'generated').length)}</span></div>
      {cvs.length === 0 ? <EmptyState>{t('Aún no has cargado CV.')}</EmptyState> : <div className="list">{cvs.map((cv) => <article className="row cv-row" key={cv.id}>
        <div><b>{areaLabel(cv.profile_type)} · {cv.language.toUpperCase()}</b><p>{cv.original_filename} · v{cv.version} · {t(extractionStatus(cv))}</p></div>
        <div className="row-actions"><button className="button-secondary" onClick={() => downloadCv(cv.id)}>{t('Descargar')}</button>
          {cv.document_kind !== 'generated' && cv.extraction_status !== 'reviewed' && <button onClick={() => reviewCv(cv)}>{t('Revisar datos')}</button>}</div></article>)}</div>}
    </section>

    {review && <section className="panel review-panel"><div className="section-heading"><div><span className="eyebrow">{t('REVISIÓN MANUAL')}</span><h2>{tf('Datos sugeridos por el CV #{0}', review.cvId)}</h2>
      <p className="muted">{t('Corrige lo que no coincida y quita los elementos que no quieras incorporar.')}</p></div><button className="button-secondary" onClick={() => setReview(null)}>{t('Cerrar')}</button></div>
      {review.extraction.ocr?.performed && <Alert tone="info">{tf('OCR local aplicado a {0} página(s). Revisa el texto detectado antes de incorporarlo.', review.extraction.ocr.pages_processed)}</Alert>}
      {review.extraction.ocr?.status === 'partial' && <Alert tone="warning">{tf('El OCR se limitó por seguridad; quedaron {0} página(s) sin procesar.', review.extraction.ocr.pages_skipped_limit)}</Alert>}
      {review.extraction.requires_ocr && !review.extraction.ocr?.performed && <Alert tone="warning">{t('El PDF parece escaneado, pero el OCR local no obtuvo texto. Puedes completar o corregir los campos manualmente.')}</Alert>}
      <h3>{t('Perfil')}</h3><div className="form-grid compact-grid">
        <label>{t('Nombre')}<input value={review.profile.full_name} onChange={(e) => updateReviewProfile('full_name', e.target.value)} /></label>
        <label>{t('Correo')}<input value={review.profile.email} onChange={(e) => updateReviewProfile('email', e.target.value)} /></label>
        <label>{t('Teléfono')}<input value={review.profile.phone} onChange={(e) => updateReviewProfile('phone', e.target.value)} /></label>
        <label>{t('LinkedIn')}<input value={review.profile.linkedin_url} onChange={(e) => updateReviewProfile('linkedin_url', e.target.value)} /></label>
        <label>{t('GitHub')}<input value={review.profile.github_url} onChange={(e) => updateReviewProfile('github_url', e.target.value)} /></label>
        <label className="wide">{t('Resumen profesional')}<textarea rows={4} value={review.profile.professional_summary} onChange={(e) => updateReviewProfile('professional_summary', e.target.value)} /></label>
      </div>
      <div className="review-subsection"><h3>{t('Experiencia sugerida')}</h3>{review.experiences.length === 0 && <EmptyState>{t('No se detectaron experiencias en una sección reconocida.')}</EmptyState>}
        {review.experiences.map((item, index) => <article className="fact-editor" key={`${index}-${item.source_excerpt}`}>
          <label className="check-label"><input type="checkbox" checked={item.include} onChange={(e) => updateReviewExperience(index, 'include', e.target.checked)} />{t('Incorporar esta experiencia')}</label>
          <p className="source-excerpt">{tf('Fuente: {0}', item.source_excerpt)}</p>
          <div className="form-grid compact-grid">
            <label>{t('Empresa')}<input value={item.company} onChange={(e) => updateReviewExperience(index, 'company', e.target.value)} /></label>
            <label>{t('Cargo (español)')}<input value={item.position || ''} onChange={(e) => updateReviewExperience(index, 'position', e.target.value)} /></label>
            <label>{t('Cargo (inglés)')}<input value={item.position_en || ''} onChange={(e) => updateReviewExperience(index, 'position_en', e.target.value)} /></label>
            <label>{t('Inicio')}<input type="date" value={item.start_date} onChange={(e) => updateReviewExperience(index, 'start_date', e.target.value)} /></label>
            <label>{t('Fin')}<input type="date" disabled={item.is_current} value={item.end_date || ''} onChange={(e) => updateReviewExperience(index, 'end_date', e.target.value || null)} /></label>
            <label className="check-label inline-check"><input type="checkbox" checked={item.is_current} onChange={(e) => { updateReviewExperience(index, 'is_current', e.target.checked); if (e.target.checked) updateReviewExperience(index, 'end_date', ''); }} />{t('Trabajo actual')}</label>
            <label>{t('Descripción (español)')}<textarea rows={3} value={item.description || ''} onChange={(e) => updateReviewExperience(index, 'description', e.target.value)} /></label>
            <label>{t('Descripción (inglés)')}<textarea rows={3} value={item.description_en || ''} onChange={(e) => updateReviewExperience(index, 'description_en', e.target.value)} /></label>
          </div></article>)}</div>
      <div className="review-subsection"><h3>{t('Competencias sugeridas')}</h3>{review.skills.length === 0 ? <EmptyState>{t('No se detectaron competencias con una sección reconocida.')}</EmptyState> : review.skills.map((skill, index) =>
        <div className="skill-editor" key={`${index}-${skill.name}`}>
          <label className="check-label"><input type="checkbox" checked={skill.include} onChange={(e) => updateReviewSkill(index, 'include', e.target.checked)} />{t('Incluir')}</label>
          <input aria-label={t('Competencia')} value={skill.name} onChange={(e) => updateReviewSkill(index, 'name', e.target.value)} />
          <select aria-label={t('Categoría')} value={skill.category} onChange={(e) => updateReviewSkill(index, 'category', e.target.value)}>
            <option value="technical">{t('Técnica')}</option><option value="tool">{t('Herramienta')}</option><option value="language">{t('Idioma')}</option><option value="domain">{t('Área de conocimiento')}</option><option value="soft_skill">{t('Habilidad interpersonal')}</option></select>
        </div>)}</div>
      <div className="review-subsection"><h3>{t('Educación y certificaciones')}</h3><div className="form-grid compact-grid">
        <label>{t('Educación detectada')}<textarea rows={4} value={review.education.join('\n')} onChange={(e) => setReview((c) => c ? { ...c, education: e.target.value.split('\n') } : c)} /></label>
        <label>{t('Certificaciones detectadas')}<textarea rows={4} value={review.certifications.join('\n')} onChange={(e) => setReview((c) => c ? { ...c, certifications: e.target.value.split('\n') } : c)} /></label>
      </div><p className="muted">{t('Una línea por antecedente. Se guardarán con el idioma del CV.')}</p></div>
      <button disabled={busy} onClick={applyExtraction}>{busy ? t('Guardando…') : t('Incorporar datos revisados')}</button>
    </section>}

    <section className="panel"><h2>{t('Validar evidencias')}</h2><p className="muted">{t('Las experiencias y competencias agregadas a mano quedan pendientes hasta que las revises.')}</p>
      {pendingEvidence.length === 0 ? <EmptyState>{t('No hay evidencias pendientes.')}</EmptyState> : <div className="list">{pendingEvidence.map((item) => <article className="row evidence-row" key={item.id}>
        <div><b>{item.excerpt || t('Antecedente del perfil')}</b><p>CV #{item.source_cv_id} · {item.experience_id ? tf('Experiencia #{0}', item.experience_id) : tf('Competencia #{0}', item.skill_id)}</p></div>
        <div className="row-actions"><button onClick={() => reviewEvidence(item.id, 'verified')}>{t('Verificar')}</button><button className="button-danger" onClick={() => reviewEvidence(item.id, 'rejected')}>{t('Rechazar')}</button></div></article>)}</div>}</section>

    <section className="panel"><div className="section-heading"><div><h2>{t('Experiencias y competencias')}</h2><p className="muted">{t('El generador de CV solo utiliza hechos verificados. También puedes añadir datos que el CV no haya permitido extraer.')}</p></div></div>
      <div className="fact-columns"><div><h3>{t('Experiencias')}</h3>{experiences.length === 0 ? <EmptyState>{t('Sin experiencias.')}</EmptyState> : experiences.map((item) => <p className="fact-line" key={item.id}>{item.position || item.position_en} · {item.company}</p>)}</div>
        <div><h3>{t('Competencias')}</h3>{skills.length === 0 ? <EmptyState>{t('Sin competencias.')}</EmptyState> : <div className="tag-cloud">{skills.map((item) => <span className="tag" key={item.id}>{item.name}</span>)}</div>}</div></div>
      <div className="fact-columns manual-entry-grid">
        <form onSubmit={addManualExperience} className="form-grid"><h3 className="wide">{t('Añadir experiencia')}</h3>
          <label>{t('Empresa')}<input required maxLength={200} value={factCompany} onChange={(e) => setFactCompany(e.target.value)} /></label>
          <label>{t('Cargo (español)')}<input required maxLength={200} value={factPosition} onChange={(e) => setFactPosition(e.target.value)} /></label>
          <label>{t('Fecha de inicio')}<input required type="date" value={factStartDate} onChange={(e) => setFactStartDate(e.target.value)} /></label>
          <label className="wide">{t('Descripción')}<input required maxLength={8000} value={factDescription} onChange={(e) => setFactDescription(e.target.value)} /></label>
          <label className="wide">{t('Evidencia o fuente')}<input required maxLength={4000} value={factEvidence} onChange={(e) => setFactEvidence(e.target.value)} /></label>
          <button disabled={busy}>{t('Guardar experiencia')}</button></form>
        <form onSubmit={addManualSkill} className="form-grid"><h3 className="wide">{t('Añadir competencia')}</h3>
          <label className="wide">{t('Competencia')}<input required maxLength={120} value={factSkill} onChange={(e) => setFactSkill(e.target.value)} /></label>
          <label className="wide">{t('Evidencia o fuente')}<input required maxLength={4000} value={factEvidence} onChange={(e) => setFactEvidence(e.target.value)} /></label>
          <button disabled={busy}>{t('Guardar competencia')}</button></form>
      </div>
    </section>

    <section className="panel"><h2>{t('Generar CV')}</h2><form onSubmit={generateCv} className="form-grid">
      <label>{t('Área')}<select value={generateType} onChange={(e) => setGenerateType(e.target.value)}>{profileTypes.map(([value, label]) => <option value={value} key={value}>{t(label)}</option>)}</select></label>
      <label>{t('Idioma')}<select value={generateLanguage} onChange={(e) => setGenerateLanguage(e.target.value as 'es' | 'en')}><option value="es">{t('Español')}</option><option value="en">{t('English')}</option></select></label>
      <label>{t('Versión')}<input value={generateVersion} onChange={(e) => setGenerateVersion(e.target.value)} /></label>
      <button disabled={busy}>{busy ? t('Generando…') : t('Generar y descargar DOCX')}</button></form></section>
  </>;
}
