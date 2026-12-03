// Tipos, etiquetas y utilidades compartidas por los paneles.
import React from 'react';
import { t, tf, tr } from './i18n';

export type Application = { id: number; company: string; role: string; job_url: string; status: string; submitted_at: string | null };

export type CV = { id: number; profile_type: string; language: 'es' | 'en'; version: string; original_filename: string; document_kind: 'source' | 'generated'; extraction_status: string; created_at: string };

export type ProfileText = { text: string; language: 'es' | 'en'; source_cv_id?: number };

export type Profile = {
  full_name: string; email: string; phone: string; linkedin_url: string; github_url: string; portfolio_url: string;
  professional_title: string; professional_title_en: string; professional_summary: string; professional_summary_en: string;
  location_country: string; preferred_languages: string[]; salary_preferences: Record<string, string | number | null>;
  availability: string; education: ProfileText[]; certifications: ProfileText[];
};

export type ExperienceDraft = {
  include: boolean; company: string; position: string | null; position_en: string | null; description: string | null;
  description_en: string | null; start_date: string; end_date: string | null; is_current: boolean; location: string | null;
  profile_types: string[]; source_excerpt: string | null;
};

export type SkillDraft = { include: boolean; name: string; category: string; proficiency: string | null; profile_types: string[] };

export type ExtractionReview = {
  cvId: number; language: 'es' | 'en'; profileType: string; extraction: any;
  profile: Record<string, string>; experiences: ExperienceDraft[]; skills: SkillDraft[];
  education: string[]; certifications: string[];
};

export const emptyProfile: Profile = {
  full_name: '', email: '', phone: '', linkedin_url: '', github_url: '', portfolio_url: '',
  professional_title: '', professional_title_en: '', professional_summary: '', professional_summary_en: '',
  location_country: '', preferred_languages: [], salary_preferences: {}, availability: '', education: [], certifications: [],
};

// Las tres áreas de búsqueda. El texto se traduce al mostrarse (areaLabel).
export const profileTypes = [
  ['software_developer', 'Desarrollo de Software'], ['data_analyst', 'Data Analyst'], ['ai_engineer', 'IA'],
] as const;
export const areaLabel = (type: string) => t(profileTypes.find(([value]) => value === type)?.[1] || type);
export const areaIcon: Record<string, string> = { software_developer: 'code', data_analyst: 'chart', ai_engineer: 'spark' };

export function profilePayload(profile: Profile) {
  return {
    ...profile,
    email: profile.email.trim() || null,
    linkedin_url: profile.linkedin_url.trim() || null,
    github_url: profile.github_url.trim() || null,
    portfolio_url: profile.portfolio_url.trim() || null,
  };
}

// External links come from third-party feeds: never render javascript:, data: or other schemes.

export function safeHref(url: string | null | undefined) {
  try { const parsed = new URL(url || ''); return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : undefined; }
  catch { return undefined; }
}

export async function responseError(response: Response, fallback: string) {
  try {
    const body = await response.json();
    if (typeof body.detail === 'string') return t(body.detail);
    if (Array.isArray(body.detail)) return `${t(fallback)} ${body.detail.map((d: any) => `${(d.loc || []).slice(1).join(' › ')}: ${d.msg}`).join(' · ')}`;
    return t(fallback);
  } catch { return t(fallback); }
}

export type Offer = {
  id: number; source: string; url: string; title: string; company: string | null; countries: string[]; remote: boolean | null;
  remote_modality: string | null; language: string | null; category: string | null; seniority: string | null; tags: string[];
  min_salary: number | null; max_salary: number | null; requirements: string | null; published_at: string | null;
  expires_at: string | null; salary_currency: string | null; city: string | null; employment_type: string | null;
  profile_types: string[]; missing_fields: string[]; status: string; evaluation: Evaluation | null;
};

export type Evaluation = {
  profile_type: string; score: number; dimension_scores: Record<string, number>; decision: 'apta' | 'revisar' | 'no_cumple';
  fit_level: string; exclusions: string[]; pending: string[]; reasons: string[]; matched_tags: string[]; missing_tags: string[];
  user_verdict: string | null;
};

export const decisionLabels: Record<string, string> = tr({ apta: 'Apta', revisar: 'Revisar', no_cumple: 'No cumple' });

export const dimensionLabels: [string, string, number][] = tr([['technical', 'Técnicas', 30], ['experience', 'Experiencia', 25], ['education', 'Formación', 15],
  ['responsibilities', 'Responsabilidades', 15], ['language', 'Idioma', 5], ['conditions', 'Condiciones', 10]]);

export type DiscoveryRun = { id: number; source: string; started_at: string; status: string; requests_made: number; offers_seen: number; offers_new: number; offers_stale: number; error: string | null };

export const modalityLabels: Record<string, string> = tr({ fully_remote: 'Remoto global', remote_local: 'Remoto local', hybrid: 'Híbrido', no_remote: 'Presencial', remote: 'Remoto (sin detalle)' });

export const seniorityLevels = ['Trainee', 'Junior', 'Semi Senior', 'Senior'];

export type CompanySource = { id: number; company: string; ats: string; board: string; enabled: boolean; last_run_at: string | null; last_status: string | null; last_count: number | null; last_error: string | null };

export const atsLabels: Record<string, string> = { greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby' };

export function sourceLabel(source: string) {
  if (source === 'getonbrd') return 'Get on Board';
  if (source === 'manual') return 'Ingresada por ti';
  return atsLabels[source.split(':')[0]] || source;
}

export type PackageAnswer = { question: string; answer: string; status: 'answered' | 'pending'; source: string | null; options?: string[] };

export type Issue = { level: 'error' | 'warning'; message: string };

export type Package = {
  id: number; offer_id: number; status: 'draft' | 'approved' | 'discarded'; profile_type: string; language: string;
  offer: { title: string; company: string | null; url: string; source: string; score: number | null; decision: string | null };
  channel: 'pilot_ats' | 'assisted'; submission: { id: number; state: string; channel: string; receipt_id: string | null; confirmed_at: string | null } | null;
  cover_letter: string; answers: PackageAnswer[]; keywords_matched: string[]; keywords_missing: string[];
  validation: Issue[]; notes: string[]; can_approve: boolean; pending_questions: number; validation_errors: number; updated_at: string;
};

export const packageStatusLabels: Record<string, string> = tr({ draft: 'Borrador', approved: 'Aprobada', discarded: 'Descartada' });

export function canSend(item: Package) {
  return !item.submission || ['failed', 'cancelled'].includes(item.submission.state);
}

export type FormFieldView = { name: string; label: string; type: string; required: boolean; value: string | null; source: string | null; status: 'ok' | 'missing' | 'invalid' | 'consent' };

export type Preview = {
  package_id: number; channel: 'pilot_ats' | 'assisted'; channel_label: string; fields: FormFieldView[];
  consents: { name: string; label: string; required: boolean }[]; blocking: string[]; questions_added: string[];
  requires_exclusion_ack: boolean; usage: { used: number; limit: number }; can_submit: boolean; paused: boolean;
  policy: { version: number; mode: string; outcome: string; reasons: { rule: string; ok: boolean; detail: string; kind: string }[] };
};

export type SubmissionEventView = { at: string; from: string | null; to: string; actor: string; detail: string | null };

export type SubmissionView = {
  id: number; package_id: number; offer_id: number; application_id: number | null; channel: 'pilot_ats' | 'assisted'; state: string;
  offer: { title: string; company: string | null; url: string; source: string }; attempts: number; max_attempts: number;
  next_attempt_at: string | null; last_error: string | null; fields: FormFieldView[]; consents: { name: string; label: string; given_at: string }[];
  documents: { kind: string; filename: string; size: number; sha256: string }[];
  receipt: { receipt_id: string; received_at: string; verified_at: string } | null;
  evidence: { text: string | null; code: string | null; recorded_at: string; warnings: string[]; file?: { filename: string; sha256: string } } | null;
  created_at: string; confirmed_at: string | null; events?: SubmissionEventView[];
};

export const submissionStateLabels: Record<string, string> = tr({
  ready: 'Listo', submitting: 'Enviando', retry_wait: 'Reintento programado', uncertain: 'Resultado incierto',
  confirmed: 'Confirmado', failed: 'Fallido', cancelled: 'Cancelado',
});

export const channelLabels: Record<string, string> = tr({ pilot_ats: 'ATS piloto (sandbox)', assisted: 'Envío asistido' });

export const fieldStatusLabels: Record<string, string> = tr({ ok: '✓', missing: 'Falta', invalid: 'Inválido', consent: 'Requiere tu consentimiento' });

export function fieldValue(field: FormFieldView) {
  if (field.type === 'file') return field.value === 'cv' ? 'CV del paquete (DOCX)' : field.value === 'letter' ? 'Carta del paquete (DOCX)' : '—';
  if (field.type === 'checkbox') return field.value === 'true' ? 'Aceptado por ti' : 'Sin aceptar';
  return field.value || '—';
}

export type GmailStatus = {
  configured: boolean; status: 'connected' | 'reauthorize' | 'disconnected'; email_address: string | null; scope: string | null;
  connected_at: string | null; last_sync_at: string | null; last_sync_status: string | null; last_error: string | null;
  messages_seen: number; counts: Record<string, number>; alerts: number; redirect_uri: string; poll_minutes: number;
  queue?: { pending: number; done: number; failed: number; dismissed: number }; last_run?: SyncRun | null; conflicts?: number;
};

// G-C: historial de pasadas y cola de sincronización de Gmail (solo metadatos; nunca contenido de correos).
export type SyncRun = {
  id: number; started_at: string; finished_at: string | null; duration_seconds: number | null;
  status: 'running' | 'ok' | 'partial' | 'error' | 'reauthorize' | 'interrupted';
  listed: number; queued: number; processed: number; ignored: number; linked: number; pending: number; errors: number;
  backlog: number; failed: number; checkpoint_before: string | null; checkpoint_after: string | null; reason: string | null;
};

export type QueueItem = {
  id: number; gmail_id: string; state: 'pending' | 'done' | 'failed' | 'dismissed'; attempts: number; last_error: string | null;
  discovered_at: string; last_attempt_at: string | null; next_attempt_at: string | null; dismissed_at: string | null; note: string | null;
};

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export const runStatusLabels: Record<string, string> = tr({
  running: 'En curso', ok: 'OK', partial: 'Parcial', error: 'Error', reauthorize: 'Reautorizar', interrupted: 'Interrumpida',
});

export type MailItem = {
  id: number; received_at: string; from_name: string | null; from_address: string | null; subject: string | null; excerpt: string | null;
  category: string; category_label: string; state: string; application_id: number | null; match_score: number; match_reasons: string[];
  action: string | null; needs_action: boolean; reviewed_at: string | null;
};

export type ApplicationEventView = { at: string; from: string | null; to: string; source: string; detail: string | null; email: MailItem | null };

export const applicationStatusLabels: Record<string, string> = tr({
  discovered: 'Descubierta', evaluated: 'Evaluada', prepared: 'Preparada', submitted: 'Postulada', in_review: 'En revisión',
  technical_test: 'Evaluación técnica', interview: 'Entrevista', rejected: 'Rechazada', offer_received: 'Oferta recibida', withdrawn: 'Retirada',
});

export const suggestedStatus: Record<string, string> = { received: 'submitted', technical_test: 'technical_test', interview: 'interview', rejection: 'rejected', offer: 'offer_received' };

export type PolicyReason = { rule: string; ok: boolean; detail: string; kind: 'block' | 'human' | 'defer' };

export type PolicyConfigView = {
  mode: 'manual' | 'supervised' | 'autonomous'; min_score: number; decisions: string[]; profile_types: string[]; seniorities: string[];
  modalities: string[]; countries: string[]; cities: string[]; min_salary: number | null; salary_currency: string; unknown_salary: 'allow' | 'human';
  exclude_companies: string[]; exclude_keywords: string[]; channels: string[]; daily_limit: number; hourly_limit: number; min_interval_minutes: number;
  window: { start: string; end: string; weekdays: number[] }; max_consecutive_failures: number; standing_consents: string[];
  standard_answers: { question: string; answer: string }[];
};

export type AutonomyOverview = {
  policy: { version: number; created_at: string; actor: string; note: string | null; config: PolicyConfigView };
  state: { paused: boolean; paused_at: string | null; paused_by: string | null; paused_reason: string | null; consecutive_failures: number;
    last_run_at: string | null; last_run_summary: Record<string, any> | null };
  limits: PolicyReason[]; global_daily_cap: number; usage: number; known_consents: string[]; known_questions: string[];
};

export type PolicyDecisionView = { id: number; created_at: string; offer_id: number; offer: { title: string; company: string | null; url: string; source: string } | null;
  package_id: number | null; policy_version: number; mode: string; outcome: string; reasons: PolicyReason[] };

export type PolicyVersionView = { version: number; created_at: string; actor: string; note: string | null; mode: string; changed: string[] };

export const modeInfo: Record<string, [string, string]> = tr({
  manual: ['Manual', 'El sistema no actúa solo. Las reglas se muestran como información cuando envías.'],
  supervised: ['Supervisado', 'Prepara y valida las postulaciones que cumplen la política y las deja en tu cola; tú apruebas y envías.'],
  autonomous: ['Autónomo', 'Además aprueba y envía, solo por canales que lo permiten (hoy, el ATS piloto), dentro del horario y los límites, y nunca si falta evidencia o consentimiento.'],
});

export const outcomeLabels: Record<string, string> = tr({ allowed: 'Permitida', deferred: 'En espera', needs_human: 'Requiere tu decisión', blocked: 'No cumple la política' });

export const weekdayLabels = tr(['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']);

export const lines = (value: string) => value.split('\n').map((v) => v.trim()).filter(Boolean);

export type Metrics = {
  generated_at: string; include_sandbox: boolean;
  kpis: { submitted: number; response_rate: number | null; interview_rate: number | null; offers_received: number; rejected: number;
    median_days_to_response: number | null; submitted_last_7_days: number; apta_active: number };
  funnel: { key: string; label: string; value: number }[];
  weekly: { week: string; submitted: number; responses: number }[];
  by_source: { source: string; label: string; offers: number; apta: number; submitted: number; responded: number }[];
  by_profile: { profile_type: string; evaluated: number; apta: number; avg_score: number | null }[];
  by_area: AreaMetrics[];
  pending: Record<string, number>;
  health: { discovery: { ok: boolean; status: string | null; last_run_at: string | null }; gmail: { ok: boolean; status: string; last_sync_at: string | null; last_sync_status: string | null };
    autonomy: { ok: boolean; mode: string; paused: boolean; paused_reason: string | null };
    backup?: { ok: boolean; check_ok: boolean; failed: string[]; last_backup: { at: string } | null }; report: { smtp_configured: boolean; gmail_send?: boolean; ok?: boolean; report_time: string } };
};

export type AreaMetrics = {
  profile_type: string; offers: number; evaluated: number; apta: number; revisar: number; no_cumple: number; avg_score: number | null;
  prepared: number; submitted: number; responded: number; advanced: number; response_rate: number | null;
  top_tags: { tag: string; count: number }[]; top_gaps: { tag: string; count: number }[];
};

export type ReportPreview = { subject: string; html: string; text: string; smtp_configured: boolean; gmail_send: boolean; channel: string | null; report_time: string };

export type ReportRunView = { id: number; created_at: string; report_date: string; trigger: string; status: string; recipient: string | null; error: string | null; summary: Record<string, number>; channel: string | null; verified_at: string | null };

export type Section = 'dashboard' | 'applications' | 'offers' | 'packages' | 'submissions' | 'mail' | 'autonomy' | 'security' | 'profile';

export const pct = (v: number | null) => v === null ? '—' : `${Math.round(v * 100)} %`;

export const pendingInfo: [string, string, Section][] = tr([
  ['email_alerts', 'Alertas de correo sin atender', 'mail'], ['email_pending', 'Correos por revisar', 'mail'],
  ['submissions_uncertain', 'Envíos inciertos o en reintento', 'submissions'], ['assisted_ready', 'Envíos asistidos sin comprobante', 'submissions'],
  ['policy_queue', 'Ofertas que requieren tu decisión', 'autonomy'], ['packages_approved_unsent', 'Aprobadas sin enviar', 'packages'],
  ['packages_draft', 'Postulaciones en borrador', 'packages'], ['followups', 'Sin respuesta: hacer seguimiento', 'applications'],
]);

export const reportStatusLabels: Record<string, string> = tr({ sent: 'Enviado', failed: 'Fallido', skipped: 'Omitido' });

export type BackupRunView = { id: number; created_at: string; kind: string; status: string; file_name: string | null; size_bytes: number | null;
  alembic_version: string | null; detail: string | null; copied_to: boolean };

export type BackupSummary = { ok: boolean; backup_ok: boolean; check_ok: boolean; failed: string[];
  last_backup: { at: string; size: number | null; copied_to: boolean } | null; last_verify: { at: string; detail: string | null } | null; last_drill: { at: string; detail: string | null } | null };

export type Inventory = { profile: Record<string, number>; activity: Record<string, number>; email: { with_content: number; ids_only: number };
  files: { count: number; bytes: number }; retention: { ignored_email_days: number; stale_offer_days: number; last_run: Record<string, any> | null } };

export const backupKindLabels: Record<string, string> = tr({ backup: 'Respaldo', verify: 'Restauración de prueba', drill: 'Simulacro completo', restore: 'Restauración' });

export const inventoryLabels: Record<string, string> = tr({ experiences: 'Experiencias', skills: 'Competencias', evidence: 'Evidencias', cvs: 'CV',
  offers: 'Ofertas', packages: 'Paquetes', submissions: 'Envíos', applications: 'Postulaciones', application_events: 'Historial de postulaciones',
  submission_events: 'Historial de envíos', policy_decisions: 'Decisiones de la política' });

export const ago = (iso: string) => { const h = (Date.now() - new Date(iso).getTime()) / 3600000; return h < 1 ? t('hace menos de 1 h') : h < 48 ? tf('hace {0} h', Math.round(h)) : tf('hace {0} días', Math.round(h / 24)); };
