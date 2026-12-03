import React from 'react';
import { t, tf, locale } from '../i18n';
import { Alert, EmptyState, PageHeader } from '../ui';
import { CV, responseError, BackupRunView, BackupSummary, Inventory, backupKindLabels, inventoryLabels, ago } from '../shared';

export function SecurityPanel() {
  const [backups, setBackups] = React.useState<{ summary: BackupSummary; runs: BackupRunView[] } | null>(null);
  const [inventory, setInventory] = React.useState<Inventory | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState('');
  async function load() {
    const [b, i] = await Promise.all([fetch('/api/privacy/backups', { cache: 'no-store' }), fetch('/api/privacy/inventory', { cache: 'no-store' })]);
    if (b.ok) setBackups(await b.json()); if (i.ok) setInventory(await i.json());
  }
  React.useEffect(() => { load(); }, []);
  async function retention() {
    if (!window.confirm(t('Se borrarán ahora los datos que ya no se necesitan según la política de retención (nunca el historial ni la auditoría). ¿Continuar?'))) return;
    setBusy(true);
    const response = await fetch('/api/privacy/retention/run', { method: 'POST' });
    const data = response.ok ? await response.json() : null;
    setMessage(data ? tf('Retención aplicada: {0} identificadores de correo, {1} ofertas vencidas y {2} archivos huérfanos eliminados.', data.ignored_emails, data.stale_offers, data.orphan_files) : await responseError(response, 'No se pudo aplicar la retención.'));
    setBusy(false); load();
  }
  const s = backups?.summary;
  return <>
    <section className="stats">
      <article><small>{t('RESPALDOS')}</small><strong>{s ? (s.ok ? t('Al día') : t('Revisar')) : '—'}</strong><span className="muted">{s?.last_backup ? ago(s.last_backup.at) : 'ninguno'}</span></article>
      <article><small>{t('ÚLTIMA PRUEBA DE RESTAURACIÓN')}</small><strong>{s?.last_verify ? ago(s.last_verify.at) : '—'}</strong></article>
      <article><small>{t('ÚLTIMO SIMULACRO COMPLETO')}</small><strong>{s?.last_drill ? ago(s.last_drill.at) : '—'}</strong></article>
      <article><small>{t('DATOS LOCALES')}</small><strong>{inventory ? `${(inventory.files.bytes / 1048576).toFixed(1)} MB` : '—'}</strong><span className="muted">{inventory?.files.count ?? 0}{' '}{t('archivos')}</span></article>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Respaldos y recuperación')}</h2>
        <p className="muted">{t('Respaldo cifrado cada día a las 21:30 con restauración de prueba, y simulacro de recuperación completa cada domingo (tareas de Windows). Se considera al día con un respaldo de menos de 36 h y una prueba de menos de 8 días.')}</p></div></div>
      {s && !s.ok && <Alert tone="warning">{!s.backup_ok ? t('No hay un respaldo correcto en las últimas 36 horas. ') : ''}{!s.check_ok ? t('No hay una restauración de prueba reciente. ') : ''}{s.failed.length ? tf('Último intento fallido: {0}.', s.failed.map((k) => backupKindLabels[k]).join(', ')) : ''}{' '}{t('Revisa que el equipo y Docker Desktop estén encendidos a esa hora, o ejecuta')} <code>./scripts/Backup-Local.ps1 -Verify</code>.</Alert>}
      {s?.last_drill?.detail && <p className="eval-line package-ok">✓ {s.last_drill.detail}</p>}
      {backups && backups.runs.length === 0 ? <p className="empty-state">{t('Aún no hay respaldos registrados.')}</p> : <table className="data-grid backup-table"><thead><tr><th>{t('Fecha')}</th><th>{t('Tipo')}</th><th>{t('Resultado')}</th><th>{t('Detalle')}</th></tr></thead>
        <tbody>{backups?.runs.map((r) => <tr key={r.id}><td>{new Date(r.created_at).toLocaleString(locale())}</td><td>{backupKindLabels[r.kind] || r.kind}</td>
          <td><span className={`tag ${r.status === 'ok' ? 'health-ok' : 'health-bad'}`}>{r.status === 'ok' ? t('✓ Correcto') : t('! Fallido')}</span></td>
          <td className="backup-detail">{r.size_bytes ? `${(r.size_bytes / 1048576).toFixed(2)} MB · ` : ''}{r.copied_to ? t('copia externa · ') : ''}{r.detail}</td></tr>)}</tbody></table>}
      <p className="muted">{t('Procedimientos comprobados (restaurar, recuperar en otro equipo, rotar secretos, responder a incidentes):')} <code>docs/operaciones/recuperacion.md</code>.</p>
    </section>
    <section className="panel">
      <div className="section-heading"><div><h2>{t('Privacidad')}</h2><p className="muted">{t('Todo se guarda en este equipo. De los correos ajenos a postulaciones solo se conserva el identificador, y se borra a los')}{' '}{inventory?.retention.ignored_email_days ?? 90} días; las ofertas vencidas en las que no actuaste se borran a los {inventory?.retention.stale_offer_days ?? 60}{' '}{t('días. El historial y la auditoría nunca se borran.')}</p></div>
        <div className="row-actions"><a className="button-link" href="/api/privacy/export">Exportar mis datos (.zip)</a><button className="button-secondary" disabled={busy} onClick={retention}>{t('Aplicar retención ahora')}</button></div></div>
      {message && <Alert tone="info">{message}</Alert>}
      {inventory && <div className="dashboard-grid">
        <table className="data-grid"><thead><tr><th>{t('Perfil')}</th><th>{t('Registros')}</th></tr></thead><tbody>{Object.entries(inventory.profile).map(([k, v]) => <tr key={k}><td>{inventoryLabels[k] || k}</td><td>{v}</td></tr>)}</tbody></table>
        <table className="data-grid"><thead><tr><th>{t('Actividad')}</th><th>{t('Registros')}</th></tr></thead><tbody>{Object.entries(inventory.activity).map(([k, v]) => <tr key={k}><td>{inventoryLabels[k] || k}</td><td>{v}</td></tr>)}
          <tr><td>{t('Correos con contenido (postulaciones)')}</td><td>{inventory.email.with_content}</td></tr><tr><td>{t('Correos ignorados (solo identificador)')}</td><td>{inventory.email.ids_only}</td></tr></tbody></table>
      </div>}
      {inventory?.retention.last_run && <p className="muted">{t('Última retención:')}{' '}{new Date(inventory.retention.last_run.ran_at).toLocaleString(locale())}.</p>}
      <p className="muted">{t('La exportación contiene datos personales (perfil, CV, postulaciones y correos vinculados): guárdala en un lugar seguro. No incluye contraseñas, tokens ni rutas internas.')}</p>
    </section>
  </>;
}
