"""Add verified experiences, skills and CV generation metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0003_profile_facts"
down_revision = "0002_profiles_and_cv"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("candidate_profiles", sa.Column("email", sa.String(length=320), nullable=True))
    op.add_column("candidate_profiles", sa.Column("phone", sa.String(length=40), nullable=True))
    op.add_column("candidate_profiles", sa.Column("linkedin_url", sa.String(length=500), nullable=True))
    op.add_column("candidate_profiles", sa.Column("github_url", sa.String(length=500), nullable=True))
    op.add_column("candidate_profiles", sa.Column("portfolio_url", sa.String(length=500), nullable=True))
    op.add_column("candidate_profiles", sa.Column("professional_title_en", sa.String(length=200), nullable=True))
    op.add_column("candidate_profiles", sa.Column("professional_summary_en", sa.Text(), nullable=True))

    op.add_column("cv_versions", sa.Column("document_kind", sa.String(length=20), nullable=False, server_default="source"))
    op.add_column("cv_versions", sa.Column("source_cv_id", sa.Integer(), nullable=True))
    op.add_column("cv_versions", sa.Column("evidence_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))
    op.create_foreign_key("fk_cv_versions_source_cv_id", "cv_versions", "cv_versions", ["source_cv_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "experiences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=False),
        sa.Column("position", sa.String(length=200), nullable=False),
        sa.Column("position_en", sa.String(length=200), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("description_en", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("profile_types", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.create_index("ix_experiences_candidate_id", "experiences", ["candidate_id"])

    op.create_table(
        "skills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("proficiency", sa.String(length=40), nullable=True),
        sa.Column("profile_types", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.UniqueConstraint("candidate_id", "name", name="uq_skill_candidate_name"),
    )
    op.create_index("ix_skills_candidate_id", "skills", ["candidate_id"])

    op.create_table(
        "profile_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("skill_id", sa.Integer(), sa.ForeignKey("skills.id", ondelete="CASCADE"), nullable=True),
        sa.Column("experience_id", sa.Integer(), sa.ForeignKey("experiences.id", ondelete="CASCADE"), nullable=True),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("source_cv_id", sa.Integer(), sa.ForeignKey("cv_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("(skill_id IS NOT NULL) <> (experience_id IS NOT NULL)", name="ck_evidence_one_target"),
        sa.CheckConstraint("status IN ('pending', 'verified', 'rejected')", name="ck_evidence_status"),
    )
    op.create_index("ix_profile_evidence_skill_id", "profile_evidence", ["skill_id"])
    op.create_index("ix_profile_evidence_experience_id", "profile_evidence", ["experience_id"])


def downgrade():
    op.drop_index("ix_profile_evidence_experience_id", table_name="profile_evidence")
    op.drop_index("ix_profile_evidence_skill_id", table_name="profile_evidence")
    op.drop_table("profile_evidence")
    op.drop_index("ix_skills_candidate_id", table_name="skills")
    op.drop_table("skills")
    op.drop_index("ix_experiences_candidate_id", table_name="experiences")
    op.drop_table("experiences")
    op.drop_constraint("fk_cv_versions_source_cv_id", "cv_versions", type_="foreignkey")
    op.drop_column("cv_versions", "evidence_ids")
    op.drop_column("cv_versions", "source_cv_id")
    op.drop_column("cv_versions", "document_kind")
    for column in ("professional_summary_en", "professional_title_en", "portfolio_url", "github_url", "linkedin_url", "phone", "email"):
        op.drop_column("candidate_profiles", column)
