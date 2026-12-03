"""Fase 7: política de autonomía versionada, estado operativo (parada de emergencia) y decisiones registradas."""
from alembic import op
import sqlalchemy as sa


revision = "0015_autonomy"
down_revision = "0014_email_integration"
branch_labels = None
depends_on = None

APPEND_ONLY = ("autonomy_policies", "policy_decisions")


def upgrade():
    op.create_table(
        "autonomy_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("actor", sa.String(20), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.Column("config", sa.JSON(), nullable=False),
    )
    op.create_table(
        "autonomy_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("paused_at", sa.DateTime(timezone=True)),
        sa.Column("paused_by", sa.String(20)),
        sa.Column("paused_reason", sa.String(500)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_summary", sa.JSON()),
        sa.CheckConstraint("id = 1", name="ck_autonomy_state_single_row"),
    )
    op.create_table(
        "policy_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("offer_id", sa.Integer(), sa.ForeignKey("job_offers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("package_id", sa.Integer(), sa.ForeignKey("application_packages.id", ondelete="RESTRICT")),
        sa.Column("policy_version", sa.Integer(), sa.ForeignKey("autonomy_policies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("inputs_hash", sa.String(64), nullable=False),
        sa.CheckConstraint("outcome IN ('allowed', 'deferred', 'needs_human', 'blocked')", name="ck_policy_decision_outcome"),
    )
    op.create_index("ix_policy_decisions_offer_id", "policy_decisions", ["offer_id"])
    op.create_index("ix_policy_decisions_outcome", "policy_decisions", ["outcome"])
    op.create_index("ix_policy_decisions_inputs_hash", "policy_decisions", ["inputs_hash"])
    op.add_column("submissions", sa.Column("policy_decision_id", sa.Integer(),
                                           sa.ForeignKey("policy_decisions.id", ondelete="RESTRICT")))
    for table in APPEND_ONLY:
        op.execute(f"""
            CREATE FUNCTION {table}_append_only() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION '{table} es de solo inserción'; END; $$ LANGUAGE plpgsql;
        """)
        op.execute(f"""
            CREATE TRIGGER {table}_no_change BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION {table}_append_only();
        """)


def downgrade():
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_change ON {table}")
        op.execute(f"DROP FUNCTION IF EXISTS {table}_append_only()")
    op.drop_column("submissions", "policy_decision_id")
    op.drop_table("policy_decisions")
    op.drop_table("autonomy_state")
    op.drop_table("autonomy_policies")
