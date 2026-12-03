"""Fase 8: registro de envíos del reporte diario."""
from alembic import op
import sqlalchemy as sa


revision = "0016_report_runs"
down_revision = "0015_autonomy"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "report_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("recipient", sa.String(320)),
        sa.Column("error", sa.String(300)),
        sa.Column("summary", sa.JSON(), nullable=False, server_default="{}"),
        sa.CheckConstraint("status IN ('sent', 'failed', 'skipped')", name="ck_report_run_status"),
    )
    op.create_index("ix_report_runs_report_date", "report_runs", ["report_date"])


def downgrade():
    op.drop_index("ix_report_runs_report_date", table_name="report_runs")
    op.drop_table("report_runs")
