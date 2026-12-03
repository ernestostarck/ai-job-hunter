"""Prepared application packages (CV, cover letter, answers, validation) awaiting human review."""
from alembic import op
import sqlalchemy as sa


revision = "0010_application_packages"
down_revision = "0009_job_evaluations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "application_packages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("offer_id", sa.Integer(), sa.ForeignKey("job_offers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("profile_type", sa.String(40), nullable=False),
        sa.Column("language", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("cv_path", sa.Text(), nullable=False),
        sa.Column("cover_letter", sa.Text(), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("facts_used", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("keywords_matched", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("keywords_missing", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("validation", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("notes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_application_packages_offer_id", "application_packages", ["offer_id"], unique=True)


def downgrade():
    op.drop_index("ix_application_packages_offer_id", table_name="application_packages")
    op.drop_table("application_packages")
