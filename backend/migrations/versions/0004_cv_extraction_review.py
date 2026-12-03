"""Persist CV extraction drafts and reviewed profile education."""
from alembic import op
import sqlalchemy as sa


revision = "0004_cv_extraction_review"
down_revision = "0003_profile_facts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("candidate_profiles", sa.Column("education", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")))
    op.add_column("candidate_profiles", sa.Column("certifications", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")))
    op.add_column("cv_versions", sa.Column("extracted_data", sa.JSON(), nullable=True))
    op.add_column("cv_versions", sa.Column("extraction_reviewed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("cv_versions", "extraction_reviewed_at")
    op.drop_column("cv_versions", "extracted_data")
    op.drop_column("candidate_profiles", "certifications")
    op.drop_column("candidate_profiles", "education")
