"""G-C: historial de sincronizaciones de Gmail, descarte en la cola y auditoría de acciones de negocio.

Aditiva:
- tabla email_sync_runs: una fila por pasada (solo metadatos y contadores; sin contenido, tokens ni credenciales);
- email_sync_items: estado «dismissed» (se recrea la restricción de estado sin tocar filas) y columnas dismissed_at
  y note (motivo opcional del descarte);
- audit_events: columnas nullable para acciones de negocio (action, email_message_id, application_id, sync_item_id,
  from_value, to_value, reason). Sin claves foráneas: la auditoría debe sobrevivir a la retención de las entidades,
  y el trigger de solo inserción impediría un ON DELETE SET NULL. El trigger y las filas existentes no cambian.

Reversible: el downgrade se niega si existen eventos de auditoría de negocio o correos descartados en la cola (se
perderían); sin ellos, revierte limpio. El historial de pasadas se pierde al revertir (es reconstruible solo en parte:
se documenta como decisión).
"""
from alembic import op
import sqlalchemy as sa


revision = "0021_gmail_history_audit"
down_revision = "0020_email_sync_next_attempt"
branch_labels = None
depends_on = None

RUN_STATES = "'running', 'ok', 'partial', 'error', 'reauthorize', 'interrupted'"


def upgrade():
    op.create_table(
        "email_sync_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("integration_id", sa.Integer(), sa.ForeignKey("email_integrations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        *[sa.Column(name, sa.Integer(), nullable=False, server_default="0")
          for name in ("listed", "queued", "processed", "ignored", "linked", "pending", "errors", "backlog", "failed")],
        sa.Column("checkpoint_before", sa.DateTime(timezone=True)),
        sa.Column("checkpoint_after", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(300)),
        sa.CheckConstraint(f"status IN ({RUN_STATES})", name="ck_email_sync_run_status"),
    )
    op.create_index("ix_email_sync_runs_integration_started", "email_sync_runs", ["integration_id", "started_at"])
    op.create_index("ix_email_sync_runs_status", "email_sync_runs", ["status"])

    op.drop_constraint("ck_email_sync_item_state", "email_sync_items", type_="check")
    op.create_check_constraint("ck_email_sync_item_state", "email_sync_items", "state IN ('pending', 'done', 'failed', 'dismissed')")
    op.add_column("email_sync_items", sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("email_sync_items", sa.Column("note", sa.String(300), nullable=True))

    for column in (sa.Column("action", sa.String(40)), sa.Column("email_message_id", sa.Integer()),
                   sa.Column("application_id", sa.Integer()), sa.Column("sync_item_id", sa.Integer()),
                   sa.Column("from_value", sa.String(60)), sa.Column("to_value", sa.String(60)),
                   sa.Column("reason", sa.String(300))):
        op.add_column("audit_events", column)
    op.create_index("ix_audit_events_action", "audit_events", ["action"])


def downgrade():
    bind = op.get_bind()
    business = bind.execute(sa.text("SELECT count(*) FROM audit_events WHERE action IS NOT NULL")).scalar()
    dismissed = bind.execute(sa.text("SELECT count(*) FROM email_sync_items WHERE state = 'dismissed'")).scalar()
    if business or dismissed:
        raise RuntimeError(f"No se revierte 0021: hay {business} eventos de auditoría de negocio y {dismissed} correos descartados "
                           "en la cola que se perderían.")
    op.drop_index("ix_audit_events_action", table_name="audit_events")
    for name in ("reason", "to_value", "from_value", "sync_item_id", "application_id", "email_message_id", "action"):
        op.drop_column("audit_events", name)
    op.drop_column("email_sync_items", "note")
    op.drop_column("email_sync_items", "dismissed_at")
    op.drop_constraint("ck_email_sync_item_state", "email_sync_items", type_="check")
    op.create_check_constraint("ck_email_sync_item_state", "email_sync_items", "state IN ('pending', 'done', 'failed')")
    op.drop_index("ix_email_sync_runs_status", table_name="email_sync_runs")
    op.drop_index("ix_email_sync_runs_integration_started", table_name="email_sync_runs")
    op.drop_table("email_sync_runs")
