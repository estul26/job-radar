"""Render tailored résumé content as Markdown, DOCX and tailoring notes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .ai import describe_ai

# Visual hierarchy: single navy accent for navigation, muted gray for secondary metadata,
# bold black for key metrics in body copy (ATS-safe plain text).
ACCENT_HEX = "1B365D"
ACCENT_COLOR = RGBColor(0x1B, 0x36, 0x5D)
BODY_COLOR = RGBColor(0x11, 0x11, 0x11)
MUTED_COLOR = RGBColor(0x55, 0x55, 0x55)

SUMMARY_BOLD_PHRASES = (
    "Tier 1 SOC alert triage",
    "Splunk ES and IBM QRadar",
    "Microsoft Sentinel",
    "CompTIA Security+ and A+",
    "three and a half years of freelance experience",
    "CompTIA A+ and Security+",
)

BULLET_BOLD_PHRASES = (
    "18 Sigma rules",
    "71 attack and 115 look-alike events",
    "SOAR playbooks (Azure Logic Apps)",
    "5 investigation playbooks",
    "7 scheduled detections",
    "approximately 12 users across three small businesses",
    "systemd timers and Python scripts",
)


def _joined(*parts: Any) -> str:
    return " | ".join(str(part).strip() for part in parts if str(part or "").strip())


def contact_lines(identity: dict[str, Any]) -> list[str]:
    """The contact lines under the name; empty fields are left out."""
    lines = [
        _joined(identity.get("location"), identity.get("phone"), identity.get("email")),
        _joined(identity.get("linkedin"), identity.get("github"), identity.get("website")),
    ]
    return [line for line in lines if line]


def experience_heading(experience: dict[str, Any]) -> str:
    return _joined(experience.get("role"), experience.get("company"), experience.get("dates"))


def skill_line(skill: dict[str, Any]) -> tuple[str, str]:
    """(category, text); the category may be empty."""
    return str(skill.get("category") or "").strip(), str(skill.get("text") or "").strip()


def project_heading(project: dict[str, Any]) -> tuple[str, str]:
    """(name, the line under it); the line may be empty."""
    return str(project.get("name") or "").strip(), _joined(project.get("details"), project.get("dates"))


# Two trailing spaces: a Markdown line break, so consecutive lines don't run together as one paragraph.
_BREAK = "  "


def _paragraph(lines: list[str]) -> list[str]:
    """One Markdown paragraph that keeps each of `lines` on its own line, then a blank line."""
    lines = [line for line in lines if line]
    return [*(line + _BREAK for line in lines[:-1]), *lines[-1:], ""] if lines else []


def _bullets(texts: list[str]) -> list[str]:
    """A Markdown list, then a blank line. The caller's previous block already ended with one."""
    return [*(f"- {text}" for text in texts), ""] if texts else []


def _bullet_texts(entry: dict[str, Any]) -> list[str]:
    return [bullet["text"] for bullet in entry.get("bullets") or []]


def markdown_resume(content: dict[str, Any]) -> str:
    """Standard Markdown: a blank line around every heading, paragraph and list, so GitHub, pandoc
    and other converters all render the same lines and bullets."""
    identity = content["identity"]
    lines = [f"# {identity['name']}", ""]
    if identity.get("headline"):
        lines += [f"**{identity['headline']}**", ""]
    lines += _paragraph(contact_lines(identity))
    lines += ["## PROFESSIONAL SUMMARY", "", content["summary"], ""]

    if content.get("technical_skills"):
        lines += ["## SKILLS", ""]
        # Categorised skills are lines of one paragraph, uncategorised ones a list; keep their order.
        labelled: list[str] = []
        plain: list[str] = []
        for skill in content["technical_skills"]:
            category, text = skill_line(skill)
            if category:
                lines += _bullets(plain)
                plain = []
                labelled.append(f"**{category}:** {text}")
            else:
                lines += _paragraph(labelled)
                labelled = []
                plain.append(text)
        lines += _paragraph(labelled) + _bullets(plain)

    if content.get("experience"):
        lines += ["## PROFESSIONAL EXPERIENCE", ""]
        for experience in content["experience"]:
            lines += [f"**{experience_heading(experience)}**", ""]
            lines += _bullets(_bullet_texts(experience))

    if content.get("projects"):
        lines += ["## PROJECTS", ""]
        for project in content["projects"]:
            name, where = project_heading(project)
            lines += _paragraph([f"**{name}**", where])
            lines += _bullets(_bullet_texts(project))

    if content.get("education"):
        lines += ["## EDUCATION", ""]
        for education in content["education"]:
            where = _joined(education.get("school"), education.get("dates"))
            lines += _paragraph([f"**{education['program']}**", where])
            lines += _bullets(_bullet_texts(education))

    if content.get("certifications"):
        lines += ["## CERTIFICATIONS", ""]
        primary = content["certifications"][:4]
        additional = content["certifications"][4:]
        lines += _bullets([cert["text"] for cert in primary])
        if additional:
            lines += ["Additional certificates: " + "; ".join(c["text"] for c in additional), ""]

    return "\n".join(lines).rstrip() + "\n"


def _set_cellless_doc_defaults(document: Document) -> None:
    section = document.sections[0]
    section.top_margin = Inches(0.45)
    section.bottom_margin = Inches(0.45)
    section.left_margin = Inches(0.55)
    section.right_margin = Inches(0.55)

    styles = document.styles
    normal = styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(9.5)
    normal.font.color.rgb = BODY_COLOR
    normal.paragraph_format.space_after = Pt(2)
    normal.paragraph_format.line_spacing = 1.0

    if "List Bullet" in styles:
        bullet = styles["List Bullet"]
        bullet.font.name = "Arial"
        bullet.font.size = Pt(9.4)
        bullet.font.color.rgb = BODY_COLOR
        bullet.paragraph_format.space_after = Pt(1)
        bullet.paragraph_format.left_indent = Inches(0.18)
        bullet.paragraph_format.first_line_indent = Inches(-0.12)


def _add_bottom_border(paragraph: Any, color_hex: str = ACCENT_HEX) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "2")
    bottom.set(qn("w:color"), color_hex)
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def _is_link_token(token: str) -> bool:
    lower = token.lower()
    return (
        "@" in token
        or lower.startswith(("http://", "https://", "www.", "github.com/", "linkedin.com/"))
        or "uig.me" in lower
    )


def _add_emphasized_runs(
    paragraph: Any,
    text: str,
    phrases: tuple[str, ...],
    limit: int = 1,
) -> None:
    """Split text into plain and bold runs (up to `limit` non-overlapping phrase matches)."""
    spans: list[tuple[int, int]] = []
    for phrase in phrases:
        if len(spans) >= limit:
            break
        start = text.find(phrase)
        if start == -1:
            continue
        end = start + len(phrase)
        if any(not (end <= s or start >= e) for s, e in spans):
            continue
        spans.append((start, end))

    if not spans:
        run = paragraph.add_run(text)
        run.font.color.rgb = BODY_COLOR
        return

    spans.sort()
    cursor = 0
    for start, end in spans:
        if start > cursor:
            run = paragraph.add_run(text[cursor:start])
            run.font.color.rgb = BODY_COLOR
        bold_run = paragraph.add_run(text[start:end])
        bold_run.bold = True
        bold_run.font.color.rgb = BODY_COLOR
        cursor = end
    if cursor < len(text):
        run = paragraph.add_run(text[cursor:])
        run.font.color.rgb = BODY_COLOR


def _add_contact_paragraph(document: Document, line: str) -> None:
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    parts = [part.strip() for part in line.split(" | ") if part.strip()]
    for idx, part in enumerate(parts):
        if idx > 0:
            sep = p.add_run(" | ")
            sep.font.name = "Arial"
            sep.font.size = Pt(8.8)
            sep.font.color.rgb = MUTED_COLOR
        run = p.add_run(part)
        run.font.name = "Arial"
        run.font.size = Pt(8.8)
        run.font.color.rgb = ACCENT_COLOR if _is_link_token(part) else MUTED_COLOR


def _add_metadata_line(document: Document, text: str) -> None:
    """Render a secondary line (URL/details/dates): URLs in accent navy, other metadata in muted gray."""
    p = document.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    segments = text.split(" | ")
    for idx, seg in enumerate(segments):
        if idx > 0:
            sep = p.add_run(" | ")
            sep.font.color.rgb = MUTED_COLOR
        # Handle "Self-directed project, https://..." so only the URL gets the accent color.
        if ", http" in seg:
            prefix, url = seg.split(", ", 1)
            r_pre = p.add_run(f"{prefix}, ")
            r_pre.font.color.rgb = MUTED_COLOR
            r_url = p.add_run(url)
            r_url.font.color.rgb = ACCENT_COLOR
        else:
            r = p.add_run(seg)
            r.font.color.rgb = ACCENT_COLOR if _is_link_token(seg) else MUTED_COLOR


def _section_heading(document: Document, text: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(6)
    paragraph.paragraph_format.space_after = Pt(2)
    paragraph.paragraph_format.keep_with_next = True
    run = paragraph.add_run(text)
    run.bold = True
    run.font.name = "Arial"
    run.font.size = Pt(10.5)
    run.font.color.rgb = ACCENT_COLOR
    _add_bottom_border(paragraph, ACCENT_HEX)


def _bullet(document: Document, text: str) -> None:
    paragraph = document.add_paragraph(style="List Bullet")
    _add_emphasized_runs(paragraph, text, BULLET_BOLD_PHRASES, limit=1)


def docx_resume(content: dict[str, Any], path: Path) -> None:
    document = Document()
    _set_cellless_doc_defaults(document)
    identity = content["identity"]

    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run(identity["name"])
    r.bold = True
    r.font.name = "Arial"
    r.font.size = Pt(16)
    r.font.color.rgb = BODY_COLOR

    if identity.get("headline"):
        p = document.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run(identity["headline"])
        r.bold = True
        r.font.name = "Arial"
        r.font.size = Pt(10.5)
        r.font.color.rgb = ACCENT_COLOR

    for line in contact_lines(identity):
        _add_contact_paragraph(document, line)

    _section_heading(document, "PROFESSIONAL SUMMARY")
    summary_p = document.add_paragraph()
    _add_emphasized_runs(summary_p, content["summary"], SUMMARY_BOLD_PHRASES, limit=len(SUMMARY_BOLD_PHRASES))

    if content.get("technical_skills"):
        _section_heading(document, "SKILLS")
        for skill in content["technical_skills"]:
            category, text = skill_line(skill)
            if not category:
                _bullet(document, text)
                continue
            p = document.add_paragraph()
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(f"{category}: ")
            r.bold = True
            r.font.color.rgb = BODY_COLOR
            r_text = p.add_run(text)
            r_text.font.color.rgb = BODY_COLOR

    if content.get("experience"):
        _section_heading(document, "PROFESSIONAL EXPERIENCE")
        for experience in content["experience"]:
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(1)
            primary = _joined(experience.get("role"), experience.get("company"))
            dates = str(experience.get("dates") or "").strip()
            if primary:
                r = p.add_run(primary)
                r.bold = True
                r.font.color.rgb = BODY_COLOR
            if primary and dates:
                r_sep = p.add_run(" | ")
                r_sep.font.color.rgb = MUTED_COLOR
            if dates:
                r_dates = p.add_run(dates)
                r_dates.font.color.rgb = MUTED_COLOR
            for bullet in experience.get("bullets", []):
                _bullet(document, bullet["text"])

    if content.get("projects"):
        _section_heading(document, "PROJECTS")
        for project in content["projects"]:
            name, where = project_heading(project)
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(name)
            r.bold = True
            r.font.color.rgb = BODY_COLOR
            if where:
                _add_metadata_line(document, where)
            for bullet in project.get("bullets", []):
                _bullet(document, bullet["text"])

    if content.get("education"):
        _section_heading(document, "EDUCATION")
        for education in content["education"]:
            p = document.add_paragraph()
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(education["program"])
            r.bold = True
            r.font.color.rgb = BODY_COLOR
            if where := _joined(education.get("school"), education.get("dates")):
                _add_metadata_line(document, where)
            for bullet in education.get("bullets", []):
                _bullet(document, bullet["text"])

    if content.get("certifications"):
        _section_heading(document, "CERTIFICATIONS")
        primary = content["certifications"][:4]
        additional = content["certifications"][4:]
        for cert in primary:
            _bullet(document, cert["text"])
        if additional:
            p = document.add_paragraph()
            r = p.add_run("Additional certificates: " + "; ".join(c["text"] for c in additional))
            r.font.color.rgb = MUTED_COLOR

    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def tailoring_notes(
    job: dict[str, Any],
    scored: dict[str, Any],
    master_version: str,
    ai_audit: dict[str, Any],
) -> str:
    def values(key: str) -> str:
        items = scored.get(key, [])
        return ", ".join(items) if items else "None"

    return "\n".join(
        [
            "# Tailoring Notes",
            "",
            f"- Master resume version: {master_version}",
            f"- Job: {job.get('title', '')} — {job.get('company', '')}",
            f"- Match score at generation: {scored.get('score', 0)}%",
            f"- Emphasized matched skills: {values('matched_skills')}",
            f"- Missing core skills NOT added to resume: {values('missing_skills')}",
            f"- Optional gaps NOT added to resume: {values('optional_missing_skills')}",
            f"- AI wording: {describe_ai(ai_audit.get('status', ''), ai_audit.get('model', ''))}",
            "",
            "Policy: deterministic selection happens first. AI may improve wording only inside the "
            "master-resume factual whitelist. Rule checks and a second AI factual-verification pass "
            "must succeed before AI wording is accepted; otherwise the deterministic resume is used.",
            "",
        ]
    )
