"""Job discovery: normalized offers with provenance, and connector run log."""
from alembic import op
import sqlalchemy as sa


revision = "0007_job_offers"
down_revision = "0006_profile_variants_projects"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_offers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("company", sa.String(200)),
        sa.Column("company_country", sa.String(10)),
        sa.Column("countries", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("remote", sa.Boolean()),
        sa.Column("remote_modality", sa.String(40)),
        sa.Column("language", sa.String(20)),
        sa.Column("category", sa.String(120)),
        sa.Column("seniority", sa.String(60)),
        sa.Column("tags", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("min_salary", sa.Integer()),
        sa.Column("max_salary", sa.Integer()),
        sa.Column("description", sa.Text()),
        sa.Column("requirements", sa.Text()),
        sa.Column("benefits", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("profile_types", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("matched_queries", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("missing_fields", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("dedupe_key", sa.String(400), nullable=False),
        sa.Column("duplicate_of_id", sa.Integer(), sa.ForeignKey("job_offers.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("raw", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source", "external_id", name="uq_job_offer_source_external"),
    )
    op.create_index("ix_job_offers_source", "job_offers", ["source"])
    op.create_index("ix_job_offers_dedupe_key", "job_offers", ["dedupe_key"])
    op.create_table(
        "discovery_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("requests_made", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("offers_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("offers_new", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("offers_stale", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
    )


def downgrade():
    op.drop_table("discovery_runs")
    op.drop_index("ix_job_offers_dedupe_key", table_name="job_offers")
    op.drop_index("ix_job_offers_source", table_name="job_offers")
    op.drop_table("job_offers")
