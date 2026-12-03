"""G-A: cola de sincronización de Gmail (correos descubiertos, pendientes, procesados y fallidos).

Solo agrega una tabla nueva: no modifica ni borra datos existentes. Guarda identificadores de Gmail, intentos y la
clase del último error; nunca contenido, asunto, remitente ni adjuntos.

Reversible: el downgrade elimina la tabla solo si no quedan correos pendientes o fallidos (si los hay, se detiene
para no perder información). Los procesados («done») se pueden reconstruir desde email_messages y Gmail.
"""
from alembic import op
import sqlalchemy as sa


revision = "0019_email_sync_items"
down_revision = "0018_backup_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "email_sync_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("integration_id", sa.Integer(), sa.ForeignKey("email_integrations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("gmail_id", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(120)),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("integration_id", "gmail_id", name="uq_email_sync_item"),
        sa.CheckConstraint("state IN ('pending', 'done', 'failed')", name="ck_email_sync_item_state"),
        sa.CheckConstraint("attempts >= 0", name="ck_email_sync_item_attempts"),
    )
    op.create_index("ix_email_sync_items_integration_id", "email_sync_items", ["integration_id"])
    op.create_index("ix_email_sync_items_open", "email_sync_items", ["integration_id", "state"])


def downgrade():
    open_items = op.get_bind().execute(sa.text("SELECT count(*) FROM email_sync_items WHERE state IN ('pending', 'failed')")).scalar()
    if open_items:
        raise RuntimeError(f"Hay {open_items} correos pendientes o fallidos en email_sync_items: procésalos antes de revertir "
                           "esta migración para no perder información.")
    op.drop_index("ix_email_sync_items_open", table_name="email_sync_items")
    op.drop_index("ix_email_sync_items_integration_id", table_name="email_sync_items")
    op.drop_table("email_sync_items")
