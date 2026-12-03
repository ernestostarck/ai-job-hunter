"""Per-profile title/summary (one CV per job profile) and projects extracted from CVs."""
from alembic import op
import sqlalchemy as sa


revision = "0006_profile_variants_projects"
down_revision = "0005_bilingual_experiences"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("candidate_profiles", sa.Column("profile_variants", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("candidate_profiles", sa.Column("projects", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("candidate_profiles", "projects")
    op.drop_column("candidate_profiles", "profile_variants")
