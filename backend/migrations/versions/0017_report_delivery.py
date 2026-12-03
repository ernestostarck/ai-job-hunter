"""Fase 8: canal de envío del reporte, Message-ID y verificación de recepción en el buzón."""
from alembic import op
import sqlalchemy as sa


revision = "0017_report_delivery"
down_revision = "0016_report_runs"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("report_runs", sa.Column("channel", sa.String(20)))
    op.add_column("report_runs", sa.Column("message_id", sa.String(300)))
    op.add_column("report_runs", sa.Column("verified_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("report_runs", "verified_at")
    op.drop_column("report_runs", "message_id")
    op.drop_column("report_runs", "channel")
