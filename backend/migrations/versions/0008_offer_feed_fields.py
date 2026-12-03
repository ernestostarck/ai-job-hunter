"""Fields provided by the Get on Board jobs feed: expiry, salary currency, city and job type."""
from alembic import op
import sqlalchemy as sa


revision = "0008_offer_feed_fields"
down_revision = "0007_job_offers"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("job_offers", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.add_column("job_offers", sa.Column("salary_currency", sa.String(10)))
    op.add_column("job_offers", sa.Column("city", sa.String(120)))
    op.add_column("job_offers", sa.Column("employment_type", sa.String(60)))


def downgrade():
    for column in ("employment_type", "city", "salary_currency", "expires_at"):
        op.drop_column("job_offers", column)
