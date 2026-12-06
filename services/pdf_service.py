"""Professional A4 PDF reports with ReportLab. Files live on disk; MySQL stores metadata only."""
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config.settings import settings
from database.connection import session_scope
from database.repository import Repository
from utils.logger import get_logger
from utils.security import safe_report_path

log = get_logger("pdf")

BLUE = colors.HexColor("#1d4ed8")
DARK = colors.HexColor("#0f1a3d")
INK = colors.HexColor("#1f2937")
MUTED = colors.HexColor("#6b7280")

DISCLAIMER = (
    "This report is AI-generated troubleshooting guidance, not a guaranteed diagnosis. Review every step before "
    "acting. Back up important data before risky operations (deleting files, registry edits, BIOS changes, "
    "disk or partition operations)."
)


@dataclass
class ReportInfo:
    id: int
    title: str
    file_name: str


# ---------------- text helpers ----------------
def _pdf_safe(text: str) -> str:
    """Core PDF fonts are WinAnsi (cp1252): drop characters they cannot render (emoji, Devanagari...)."""
    text = text.replace("\u2192", "->").replace("\u2713", "OK").replace("\u2022", "-")
    return text.encode("cp1252", "ignore").decode("cp1252")


def _inline(text: str) -> str:
    t = xml_escape(_pdf_safe(text))
    t = re.sub(r"`([^`]+)`", r'<font face="Courier" color="#1d4ed8">\1</font>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return t


def _para(text: str, style: ParagraphStyle, markup: bool = True) -> Paragraph:
    try:
        return Paragraph(_inline(text) if markup else xml_escape(_pdf_safe(text)), style)
    except Exception:  # malformed markup -> plain text
        return Paragraph(xml_escape(_pdf_safe(text)), style)


def _styles() -> Dict[str, ParagraphStyle]:
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14.5, textColor=INK, spaceAfter=4)
    return {
        "body": body,
        "h1": ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=BLUE,
                             spaceBefore=14, spaceAfter=4, keepWithNext=1),
        "h2": ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=10.5, textColor=DARK,
                             spaceBefore=6, keepWithNext=1),
        "bullet": ParagraphStyle("bullet", parent=body, leftIndent=16, bulletIndent=4),
        "code": ParagraphStyle("code", parent=body, fontName="Courier", fontSize=8.5, leading=11,
                               backColor=colors.HexColor("#f1f5f9"), borderPadding=6, leftIndent=6, rightIndent=6,
                               spaceBefore=6, spaceAfter=10, wordWrap="CJK"),
        "warn": ParagraphStyle("warn", parent=body, backColor=colors.HexColor("#fef2f2"),
                               borderColor=colors.HexColor("#ef4444"), borderWidth=0.8, borderPadding=6,
                               leftIndent=6, rightIndent=6, spaceBefore=4, spaceAfter=8),
        "problem": ParagraphStyle("problem", parent=body, backColor=colors.HexColor("#eff6ff"), borderPadding=8,
                                  leftIndent=8, rightIndent=8, spaceAfter=10),
        "small": ParagraphStyle("small", parent=body, fontSize=8.5, textColor=MUTED),
    }


# ---------------- markdown parsing ----------------
_HEADING = re.compile(r"^#{1,4}\s*(?:\d+[.)]\s*)?(.+?)\s*#*$")
_SECTION_KEYS = [
    ("final summary", "final"), ("problem summary", "summary"), ("understanding", "understanding"),
    ("root cause", "root_causes"), ("prerequisite", "prereq"), ("required tools", "prereq"),
    ("step-by-step", "steps"), ("step by step", "steps"), ("expected result", "expected"),
    ("verification", "verification"), ("alternative", "alternatives"), ("prevention", "prevention"),
]


def parse_sections(md: str) -> Dict[str, str]:
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    in_code = False
    for line in md.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else _HEADING.match(line.strip())
        if m:
            title = m.group(1).lower()
            current = next((k for needle, k in _SECTION_KEYS if needle in title), None)
            if current is None:
                current = "other"
            sections.setdefault(current, [])
            continue
        if current:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items() if "\n".join(v).strip()}


def extract_code_blocks(md: str) -> List[str]:
    return [b.strip("\n") for b in re.findall(r"```[^\n]*\n(.*?)```", md, flags=re.S) if b.strip()]


def extract_warnings(md: str) -> List[str]:
    out = []
    for line in md.splitlines():
        s = line.strip().lstrip("-*•> ").strip()
        if s and re.search(r"\bwarning\b|\bcaution\b|\bbackup\b|\bback up\b|\bdata loss\b|\birreversible\b", s, re.I):
            if len(s) < 400 and not s.startswith("```"):
                out.append(s)
    return list(dict.fromkeys(out))[:8]


def md_to_flowables(md: str, st: Dict[str, ParagraphStyle]) -> list:
    flow: list = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            i += 1
            block = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            html = "<br/>".join(xml_escape(_pdf_safe(l)).replace(" ", "&nbsp;") or "&nbsp;" for l in block)
            flow.append(Paragraph(html, st["code"]))
            continue
        if not stripped:
            i += 1
            continue
        h = _HEADING.match(stripped)
        if h:
            flow.append(_para(h.group(1), st["h2"]))
        elif re.match(r"^[-*•]\s+", stripped):
            flow.append(_para(re.sub(r"^[-*•]\s+", "", stripped), _bullet(st, "\u2022")))
        elif re.match(r"^\d+[.)]\s+", stripped):
            num = re.match(r"^(\d+)[.)]\s+", stripped).group(1)
            flow.append(_para(re.sub(r"^\d+[.)]\s+", "", stripped), _bullet(st, f"{num}.")))
        elif re.match(r"^(warning|caution)\b", stripped, re.I):
            flow.append(_para(stripped, st["warn"]))
        else:
            flow.append(_para(stripped, st["body"]))
        i += 1
    return flow


def _bullet(st: Dict[str, ParagraphStyle], text: str) -> ParagraphStyle:
    style = ParagraphStyle(f"b{text}", parent=st["bullet"], bulletText=text)
    return style


# ---------------- PDF building ----------------
def _page_decor(report_id: int):
    def draw(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(BLUE)
        canvas.rect(0, h - 8 * mm, w, 8 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 8.5)
        canvas.drawString(18 * mm, h - 5.3 * mm, "TechSolve AI")
        canvas.setFont("Helvetica", 8.5)
        canvas.drawRightString(w - 18 * mm, h - 5.3 * mm, f"Solution Report #{report_id}")
        canvas.setStrokeColor(colors.HexColor("#d1d5db"))
        canvas.line(18 * mm, 14 * mm, w - 18 * mm, 14 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(18 * mm, 9.5 * mm, "AI-generated guidance - verify before running commands.")
        canvas.drawRightString(w - 18 * mm, 9.5 * mm, f"Page {doc.page}")
        canvas.restoreState()
    return draw


def _now_local() -> datetime:
    try:
        return datetime.now(ZoneInfo(settings.timezone))
    except Exception:  # noqa: BLE001
        return datetime.now(timezone.utc)


def build_pdf(path: Path, report_id: int, user: dict, title: str, problem: str, answer_md: str) -> None:
    st = _styles()
    secs = parse_sections(answer_md)
    codes = extract_code_blocks(answer_md)
    warnings = extract_warnings(answer_md)

    doc = SimpleDocTemplate(
        str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm, bottomMargin=20 * mm,
        title=f"TechSolve AI Report #{report_id}", author="TechSolve AI",
    )
    story: list = []

    banner = Table(
        [[Paragraph('<font color="white" size="20"><b>TechSolve AI</b></font>', st["body"])],
         [Paragraph('<font color="#bfdbfe" size="10">AI-Powered Technical Troubleshooting Report</font>', st["body"])]],
        colWidths=[doc.width],
    )
    banner.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), DARK), ("LEFTPADDING", (0, 0), (-1, -1), 12),
                                ("TOPPADDING", (0, 0), (-1, 0), 12), ("BOTTOMPADDING", (0, -1), (-1, -1), 12)]))
    story += [banner, Spacer(1, 8)]

    meta_rows = [
        ["Report ID", f"#{report_id}"],
        ["Generated", _now_local().strftime("%d %b %Y, %I:%M %p")],
        ["Prepared for", f"{_pdf_safe(user['name'])} ({_pdf_safe(user['email'])})"],
        ["Conversation", _pdf_safe(title)],
    ]
    meta = Table([[Paragraph(f"<b>{a}</b>", st["small"]), _para(b, st["body"], markup=False)] for a, b in meta_rows],
                 colWidths=[32 * mm, doc.width - 32 * mm])
    meta.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#e5e7eb")),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(meta)

    counter = [0]

    def section(name: str, flowables: list) -> None:
        if not flowables:
            return
        counter[0] += 1
        story.append(_para(f"{counter[0]}. {name}", st["h1"]))
        story.append(HRFlowable(width="100%", thickness=0.8, color=BLUE, spaceAfter=6))
        story.extend(flowables)

    section("Original Problem Description", [_para(problem, st["problem"], markup=False)])
    analysis = "\n\n".join(x for x in (secs.get("summary"), secs.get("understanding")) if x)
    section("Problem Analysis", md_to_flowables(analysis, st))
    section("Possible Root Causes", md_to_flowables(secs.get("root_causes", ""), st))
    section("Required Tools & Prerequisites", md_to_flowables(secs.get("prereq", ""), st))
    steps = "\n\n".join(x for x in (secs.get("steps"), secs.get("expected") and "Expected results\n" + secs["expected"]) if x)
    if not secs:  # unstructured answer: include everything
        steps = answer_md
    section("Step-by-Step Solution", md_to_flowables(steps, st))
    if codes:
        section("Commands & Code Snippets", md_to_flowables("\n\n".join(f"```\n{c}\n```" for c in codes), st))
    warn_flow = [_para("WARNING: " + w if not re.match(r"^(warning|caution)", w, re.I) else w, st["warn"]) for w in warnings]
    warn_flow.append(_para(DISCLAIMER, st["small"]))
    section("Warnings & Precautions", warn_flow)
    section("Verification Steps", md_to_flowables(secs.get("verification", ""), st))
    extra = "\n\n".join(x for x in (secs.get("alternatives") and "Alternative solutions\n" + secs["alternatives"],
                                     secs.get("prevention") and "Prevention tips\n" + secs["prevention"]) if x)
    section("Alternatives & Prevention", md_to_flowables(extra, st))
    section("Final Summary", md_to_flowables(secs.get("final", ""), st))

    doc.build(story, onFirstPage=_page_decor(report_id), onLaterPages=_page_decor(report_id))


# ---------------- service ----------------
def _select_answer(messages) -> Tuple[str, str]:
    users = [m for m in messages if m.role == "user"]
    assistants = [m for m in messages if m.role == "assistant"]
    if not users or not assistants:
        raise ValueError("Get an AI answer first, then generate the report.")
    structured = [m for m in assistants if re.search(r"step[- ]by[- ]step", m.content, re.I)]
    return users[0].content, (structured or assistants)[-1].content


class ReportService:
    def generate_report(self, user_id: int, conversation_id: int) -> ReportInfo:
        settings.reports_dir.mkdir(parents=True, exist_ok=True)
        path: Optional[Path] = None
        try:
            with session_scope() as s:
                repo = Repository(s)
                user, conv = repo.get_user(user_id), repo.get_conversation(user_id, conversation_id)
                if not user or not conv:
                    raise PermissionError("Conversation not found.")
                problem, answer = _select_answer(repo.list_messages(user_id, conversation_id))
                report = repo.create_report(user_id, conv.id, conv.title, answer, "pending.pdf")
                file_name = f"report_{user_id}_{report.id}_{uuid.uuid4().hex[:12]}.pdf"
                path = safe_report_path(settings.reports_dir, file_name)
                build_pdf(path, report.id, {"name": user.full_name, "email": user.email}, conv.title, problem, answer)
                report.file_name = file_name
                return ReportInfo(report.id, conv.title, file_name)
        except Exception:
            if path and path.exists():
                path.unlink(missing_ok=True)
            raise

    def read_report(self, user_id: int, report_id: int) -> Optional[Tuple[str, bytes]]:
        with session_scope() as s:
            report = Repository(s).get_report(user_id, report_id)  # ownership check
            if not report:
                return None
            title, file_name = report.report_title, report.file_name
        path = safe_report_path(settings.reports_dir, file_name)
        if not path.exists():
            return None
        return title, path.read_bytes()

    def delete_report(self, user_id: int, report_id: int) -> bool:
        with session_scope() as s:
            file_name = Repository(s).delete_report(user_id, report_id)
        if file_name is None:
            return False
        try:
            safe_report_path(settings.reports_dir, file_name).unlink(missing_ok=True)
        except ValueError:
            log.warning("Skipped deleting file with unsafe name")
        return True
