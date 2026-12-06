"""CSV / Excel exports for the admin panel.

User-controlled text (names, question titles) ends up in these files, so every string cell is
neutralised against spreadsheet formula injection (a title like  =HYPERLINK(...)  would otherwise
execute when an admin opens the file in Excel).
"""
from datetime import datetime, timezone
from io import BytesIO
from typing import Dict, Optional

import pandas as pd

from services import admin_service as admin
from services.admin_service import Period

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value):
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def sanitize_df(df: pd.DataFrame) -> pd.DataFrame:
    return df.map(sanitize_cell)


def _flat(df: pd.DataFrame) -> pd.DataFrame:
    """Turn a named date index (time series) into a normal first column."""
    if df.index.name:
        df = df.reset_index()
        first = df.columns[0]
        df[first] = pd.to_datetime(df[first]).dt.strftime("%Y-%m-%d")
    return df


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    # utf-8-sig so Excel opens non-ASCII names (e.g. Hindi) correctly.
    return sanitize_df(_flat(df)).to_csv(index=False).encode("utf-8-sig")


def file_stem(kind: str, period: Period) -> str:
    return f"techsolve_{kind}_{period.start:%Y%m%d}_{period.end:%Y%m%d}"


def _summary_frame(kpis: dict, period: Period) -> pd.DataFrame:
    def pct(v):
        return "n/a" if v is None else f"{v}%"

    rows = [
        ("Report period", period.label()),
        ("Generated at (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")),
        ("", ""),
        ("Total registered users (all time)", kpis["total_users"]),
        ("New users in period", kpis["new_users"]),
        ("Active users in period (signed in)", kpis["active_users"]),
        ("Visits (sign-ins) in period", kpis["visits"]),
        ("", ""),
        ("Questions asked", kpis["questions"]),
        ("Solved", kpis["solved"]),
        ("Not solved", kpis["unsolved"]),
        ("Pending (no verdict yet)", kpis["pending"]),
        ("Solve rate (of rated questions)", pct(kpis["solve_rate"])),
        ("Feedback rate (questions rated)", pct(kpis["feedback_rate"])),
        ("", ""),
        ("AI calls", kpis["ai_calls"]),
        ("Total tokens", kpis["total_tokens"]),
        ("Prompt tokens", kpis["prompt_tokens"]),
        ("Completion tokens", kpis["completion_tokens"]),
        ("Average tokens per AI call", kpis["avg_tokens_per_call"]),
        ("PDF reports generated", kpis["reports"]),
    ]
    return pd.DataFrame(rows, columns=["Metric", "Value"])


def _style_sheet(ws, df: pd.DataFrame) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F5FE0")
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    for i, col in enumerate(df.columns, start=1):
        sample = [len(str(col))] + [len(str(v)) for v in df[col].head(200)]
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(sample) + 3, 60)


def build_workbook(admin_id: int, period: Period, granularity: str) -> bytes:
    """Full multi-sheet Excel report. Raises AdminAccessError for non-admins."""
    kpis = admin.overview(admin_id, period)
    users = admin.users_table(admin_id, period)
    questions = admin.questions_table(admin_id, period)
    series = _flat(admin.timeseries(admin_id, period, granularity))
    models = admin.tokens_by_model(admin_id, period)
    tokens_by_user = users[
        ["User ID", "Name", "Email", "Tokens used", "Prompt tokens", "Completion tokens", "AI calls",
         "Avg tokens / question"]
    ].sort_values("Tokens used", ascending=False)

    sheets: Dict[str, pd.DataFrame] = {
        "Summary": _summary_frame(kpis, period),
        "Users": users,
        "Questions": questions,
        "Solved": questions[questions["Status"] == "Solved"],
        "Not solved": questions[questions["Status"] == "Not solved"],
        "Pending": questions[questions["Status"] == "Pending"],
        f"Tokens by {granularity.lower()}": series[["Period", "Tokens", "Prompt tokens", "Completion tokens"]],
        "Tokens by user": tokens_by_user,
        "Tokens by model": models,
    }
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl", datetime_format="yyyy-mm-dd hh:mm") as writer:
        for name, df in sheets.items():
            clean = sanitize_df(df)
            clean.to_excel(writer, sheet_name=name[:31], index=False)
            _style_sheet(writer.sheets[name[:31]], clean)
    return buf.getvalue()
