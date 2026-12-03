"""Company ATS job boards to follow, seeded with boards verified on 2026-11-29 to have jobs reachable from Chile."""
from alembic import op
import sqlalchemy as sa


revision = "0012_company_sources"
down_revision = "0011_audit_events"
branch_labels = None
depends_on = None

SEED = [
    ("Fintual", "lever", "fintual"), ("Xepelin", "lever", "xepelin"), ("Toptal", "lever", "toptal"),
    ("Toku", "ashby", "toku"), ("Nubank", "ashby", "nubank"),
    ("Cabify", "greenhouse", "cabify"), ("Wizeline", "greenhouse", "wizeline"),
]


def upgrade():
    table = op.create_table(
        "company_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company", sa.String(200), nullable=False),
        sa.Column("ats", sa.String(20), nullable=False),
        sa.Column("board", sa.String(100), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(20)),
        sa.Column("last_count", sa.Integer()),
        sa.Column("last_error", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("ats", "board", name="uq_company_source_board"),
    )
    op.bulk_insert(table, [{"company": c, "ats": a, "board": b, "enabled": True} for c, a, b in SEED])


def downgrade():
    op.drop_table("company_sources")
