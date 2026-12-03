"""Create application tracking table."""
from alembic import op
import sqlalchemy as sa

revision = "0001_applications"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "applications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=200), nullable=False),
        sa.Column("job_url", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="submitted"),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("job_url", name="uq_application_job_url"),
    )

def downgrade():
    op.drop_table("applications")
