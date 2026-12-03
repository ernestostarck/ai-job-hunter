"""Phase 6: submissions (assisted and pilot ATS), append-only submission history, approved package digest."""
from alembic import op
import sqlalchemy as sa


revision = "0013_submissions"
down_revision = "0012_company_sources"
branch_labels = None
depends_on = None

LIVE_STATES = "('ready', 'submitting', 'retry_wait', 'uncertain', 'confirmed')"


def upgrade():
    op.add_column("application_packages", sa.Column("approved_digest", sa.String(64)))
    op.create_table(
        "submissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("package_id", sa.Integer(), sa.ForeignKey("application_packages.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("offer_id", sa.Integer(), sa.ForeignKey("job_offers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("applications.id", ondelete="SET NULL")),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="ready"),
        sa.Column("idempotency_key", sa.String(64), nullable=False, unique=True),
        sa.Column("package_digest", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("fields", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("documents", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("consents", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("receipt", sa.JSON()),
        sa.Column("evidence", sa.JSON()),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("channel IN ('pilot_ats', 'assisted')", name="ck_submission_channel"),
        sa.CheckConstraint("state IN ('ready', 'submitting', 'retry_wait', 'uncertain', 'confirmed', 'failed', 'cancelled')",
                           name="ck_submission_state"),
        # A confirmed submission always carries its proof.
        sa.CheckConstraint("state <> 'confirmed' OR receipt IS NOT NULL OR evidence IS NOT NULL", name="ck_submission_proof"),
    )
    op.create_index("ix_submissions_package_id", "submissions", ["package_id"])
    op.create_index("ix_submissions_offer_id", "submissions", ["offer_id"])
    op.create_index("ix_submissions_state", "submissions", ["state"])
    # Duplicate protection at the database level: one live submission per offer.
    op.execute(f"CREATE UNIQUE INDEX uq_submission_live_offer ON submissions (offer_id) WHERE state IN {LIVE_STATES}")

    op.create_table(
        "submission_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("submission_id", sa.Integer(), sa.ForeignKey("submissions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("from_state", sa.String(20)),
        sa.Column("to_state", sa.String(20), nullable=False),
        sa.Column("actor", sa.String(20), nullable=False),
        sa.Column("detail", sa.Text()),
    )
    op.create_index("ix_submission_events_submission_id", "submission_events", ["submission_id"])
    op.execute("""
        CREATE FUNCTION submission_events_append_only() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'submission_events is append-only'; END; $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER submission_events_no_change BEFORE UPDATE OR DELETE ON submission_events
        FOR EACH ROW EXECUTE FUNCTION submission_events_append_only();
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS submission_events_no_change ON submission_events")
    op.execute("DROP FUNCTION IF EXISTS submission_events_append_only()")
    op.drop_table("submission_events")
    op.drop_table("submissions")
    op.drop_column("application_packages", "approved_digest")
