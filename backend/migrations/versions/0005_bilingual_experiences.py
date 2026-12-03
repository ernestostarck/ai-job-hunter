"""Allow experience facts to be recorded in either available language."""
from alembic import op
import sqlalchemy as sa


revision = "0005_bilingual_experiences"
down_revision = "0004_cv_extraction_review"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("experiences", "position", existing_type=sa.String(length=200), nullable=True)
    op.alter_column("experiences", "description", existing_type=sa.Text(), nullable=True)


def downgrade():
    op.execute("UPDATE experiences SET position = COALESCE(position, position_en, 'Sin cargo')")
    op.execute("UPDATE experiences SET description = COALESCE(description, description_en, 'Sin descripción')")
    op.alter_column("experiences", "description", existing_type=sa.Text(), nullable=False)
    op.alter_column("experiences", "position", existing_type=sa.String(length=200), nullable=False)
