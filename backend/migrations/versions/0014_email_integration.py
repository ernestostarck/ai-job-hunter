"""Gmail integration: connected mailbox, processed emails and append-only application status history."""
from alembic import op
import sqlalchemy as sa


revision = "0014_email_integration"
down_revision = "0013_submissions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "email_integrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(20), nullable=False, unique=True),
        sa.Column("email_address", sa.String(320)),
        sa.Column("refresh_token_encrypted", sa.Text()),
        sa.Column("scope", sa.String(300)),
        sa.Column("status", sa.String(20), nullable=False, server_default="disconnected"),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("last_sync_status", sa.String(20)),
        sa.Column("last_error", sa.String(300)),
        sa.Column("watermark", sa.DateTime(timezone=True)),
        sa.Column("messages_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("status IN ('connected', 'reauthorize', 'disconnected')", name="ck_email_integration_status"),
    )
    op.create_table(
        "email_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("gmail_id", sa.String(64), nullable=False, unique=True),
        sa.Column("thread_id", sa.String(64)),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_name", sa.String(200)),
        sa.Column("from_address", sa.String(320)),
        sa.Column("subject", sa.String(500)),
        sa.Column("body_excerpt", sa.Text()),
        sa.Column("body_sha256", sa.String(64)),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("applications.id", ondelete="SET NULL")),
        sa.Column("match_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("match_reasons", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("action", sa.String(300)),
        sa.Column("needs_action", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('linked', 'pending', 'ignored', 'dismissed')", name="ck_email_message_state"),
        # Data minimization: an ignored message keeps no content.
        sa.CheckConstraint("state <> 'ignored' OR (body_excerpt IS NULL AND subject IS NULL AND from_address IS NULL)",
                           name="ck_email_ignored_has_no_content"),
    )
    op.create_index("ix_email_messages_received_at", "email_messages", ["received_at"])
    op.create_index("ix_email_messages_state", "email_messages", ["state"])
    op.create_index("ix_email_messages_application_id", "email_messages", ["application_id"])
    op.create_table(
        "application_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("applications.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("from_status", sa.String(40)),
        sa.Column("to_status", sa.String(40), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("email_message_id", sa.Integer(), sa.ForeignKey("email_messages.id", ondelete="RESTRICT")),
        sa.Column("detail", sa.Text()),
    )
    op.create_index("ix_application_events_application_id", "application_events", ["application_id"])
    op.execute("""
        CREATE FUNCTION application_events_append_only() RETURNS trigger AS $$
        BEGIN RAISE EXCEPTION 'application_events is append-only'; END; $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER application_events_no_change BEFORE UPDATE OR DELETE ON application_events
        FOR EACH ROW EXECUTE FUNCTION application_events_append_only();
    """)


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS application_events_no_change ON application_events")
    op.execute("DROP FUNCTION IF EXISTS application_events_append_only()")
    op.drop_table("application_events")
    op.drop_table("email_messages")
    op.drop_table("email_integrations")
