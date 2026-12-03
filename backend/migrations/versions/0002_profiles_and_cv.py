"""Add candidate profile, CV storage metadata, and application creation time."""
from alembic import op
import sqlalchemy as sa

revision = "0002_profiles_and_cv"
down_revision = "0001_applications"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("applications", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE applications SET created_at = submitted_at WHERE created_at IS NULL")
    op.alter_column("applications", "created_at", nullable=False, server_default=sa.func.now())
    op.alter_column("applications", "submitted_at", nullable=True, server_default=None)

    op.create_table(
        "candidate_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("full_name", sa.String(length=200), nullable=True),
        sa.Column("professional_title", sa.String(length=200), nullable=True),
        sa.Column("professional_summary", sa.Text(), nullable=True),
        sa.Column("location_country", sa.String(length=100), nullable=True),
        sa.Column("preferred_languages", sa.JSON(), nullable=False),
        sa.Column("salary_preferences", sa.JSON(), nullable=False),
        sa.Column("availability", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "cv_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("profile_type", sa.String(length=40), nullable=False),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_cv_versions_candidate_id", "cv_versions", ["candidate_id"])

def downgrade():
    op.drop_index("ix_cv_versions_candidate_id", table_name="cv_versions")
    op.drop_table("cv_versions")
    op.drop_table("candidate_profiles")
    op.drop_column("applications", "created_at")
