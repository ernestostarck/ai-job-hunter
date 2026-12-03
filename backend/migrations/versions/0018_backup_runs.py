"""Fase 9: registro de respaldos, verificaciones y simulacros (lo escriben los scripts; la API solo lo lee)."""
from alembic import op
import sqlalchemy as sa


revision = "0018_backup_runs"
down_revision = "0017_report_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "backup_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("file_name", sa.String(200)),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("alembic_version", sa.String(64)),
        sa.Column("detail", sa.Text()),
        sa.Column("copied_to", sa.String(300)),
        sa.CheckConstraint("kind IN ('backup', 'verify', 'drill', 'restore')", name="ck_backup_run_kind"),
        sa.CheckConstraint("status IN ('ok', 'failed')", name="ck_backup_run_status"),
    )
    op.create_index("ix_backup_runs_created_at", "backup_runs", ["created_at"])


def downgrade():
    op.drop_index("ix_backup_runs_created_at", table_name="backup_runs")
    op.drop_table("backup_runs")
