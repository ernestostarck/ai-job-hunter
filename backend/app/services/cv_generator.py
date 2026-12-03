from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from ..models import CandidateProfile, Experience, Skill

LABELS = {
    "es": {"summary": "Perfil profesional", "skills": "Competencias", "experience": "Experiencia profesional", "education": "Educación", "certifications": "Certificaciones", "projects": "Proyectos destacados", "current": "Actualidad"},
    "en": {"summary": "Professional summary", "skills": "Skills", "experience": "Professional experience", "education": "Education", "certifications": "Certifications", "projects": "Featured projects", "current": "Present"},
}


def generate_cv(profile: CandidateProfile, language: str, experiences: list[Experience], skills: list[Skill],
                profile_type: str | None = None) -> BytesIO:
    suffix = "_en" if language == "en" else ""
    variant = (profile.profile_variants or {}).get(profile_type) or {}
    title = variant.get("title" + suffix) or getattr(profile, "professional_title" + suffix)
    summary = variant.get("summary" + suffix) or getattr(profile, "professional_summary" + suffix)
    if not profile.full_name or not title or not summary:
        raise ValueError("Falta nombre, título profesional o resumen en el idioma solicitado")

    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.75)
    section.right_margin = Inches(0.75)

    name = document.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = name.add_run(profile.full_name or "")
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(27, 75, 59)
    heading = document.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.add_run(title).font.size = Pt(13)

    contact = [x for x in (profile.email, profile.phone, profile.location_country, profile.linkedin_url,
                            profile.github_url, profile.portfolio_url) if x]
    if contact:
        p = document.add_paragraph(" · ".join(str(x) for x in contact))
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in p.runs:
            run.font.size = Pt(9)

    labels = LABELS[language]
    document.add_heading(labels["summary"], level=1)
    document.add_paragraph(summary)

    if skills:
        document.add_heading(labels["skills"], level=1)
        document.add_paragraph(" · ".join(skill.name for skill in skills))

    projects = [item for item in (profile.projects or []) if item.get("language") == language
                and (not profile_type or profile_type in (item.get("profile_types") or []))]
    if projects:
        document.add_heading(labels["projects"], level=1)
        for item in projects:
            p = document.add_paragraph(style="List Bullet")
            p.add_run(item["name"]).bold = True
            if item.get("description"):
                p.add_run(f": {item['description']}")

    education = [item["text"] for item in (profile.education or []) if item.get("language") == language]
    if education:
        document.add_heading(labels["education"], level=1)
        for item in education:
            document.add_paragraph(item, style="List Bullet")

    certifications = [item["text"] for item in (profile.certifications or []) if item.get("language") == language]
    if certifications:
        document.add_heading(labels["certifications"], level=1)
        for item in certifications:
            document.add_paragraph(item, style="List Bullet")

    if experiences:
        document.add_heading(labels["experience"], level=1)
        for experience in experiences:
            position = experience.position_en if language == "en" else experience.position
            description = experience.description_en if language == "en" else experience.description
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(5)
            role = p.add_run(f"{position} | {experience.company}")
            role.bold = True
            dates = f"{experience.start_date:%Y-%m} – "
            dates += labels["current"] if experience.is_current else (f"{experience.end_date:%Y-%m}" if experience.end_date else "")
            document.add_paragraph(dates)
            if experience.location:
                document.add_paragraph(experience.location)
            document.add_paragraph(description)

    buffer = BytesIO()
    document.save(buffer)
    buffer.seek(0)
    return buffer
