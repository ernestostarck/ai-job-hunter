"""Rule-based fit evaluation per job offer, with the candidate's review."""
from alembic import op
import sqlalchemy as sa


revision = "0009_job_evaluations"
down_revision = "0008_offer_feed_fields"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_evaluations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("offer_id", sa.Integer(), sa.ForeignKey("job_offers.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("profile_type", sa.String(40), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("dimension_scores", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("fit_level", sa.String(10), nullable=False),
        sa.Column("exclusions", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("pending", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("reasons", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("requirements", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("matched_tags", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("missing_tags", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("evaluator_version", sa.String(40), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("user_verdict", sa.String(20)),
        sa.Column("user_note", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_job_evaluations_offer_id", "job_evaluations", ["offer_id"], unique=True)


def downgrade():
    op.drop_index("ix_job_evaluations_offer_id", table_name="job_evaluations")
    op.drop_table("job_evaluations")
