"""Server-side PDF reports built only from stored data.

Two documents exist: one incident report and one daily operations report. Both
render the numbers the API already computed; nothing is estimated here.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

__all__ = ["incident_pdf", "daily_pdf"]

NAVY = colors.HexColor("#0b1220")
CYAN = colors.HexColor("#0891b2")
INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#6b7280")


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "SLTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=19,
            leading=23, alignment=0, textColor=INK, spaceAfter=2,
        ),
        "eyebrow": ParagraphStyle(
            "SLEyebrow", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8,
            leading=10, textColor=CYAN, spaceAfter=6,
        ),
        "h2": ParagraphStyle(
            "SLH2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=12,
            leading=15, textColor=INK, spaceBefore=10, spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "SLBody", parent=base["BodyText"], fontName="Helvetica", fontSize=9,
            leading=13, textColor=INK,
        ),
        "small": ParagraphStyle(
            "SLSmall", parent=base["BodyText"], fontName="Helvetica", fontSize=8,
            leading=11, textColor=MUTED,
        ),
        "cell": ParagraphStyle(
            "SLCell", parent=base["BodyText"], fontName="Helvetica", fontSize=8,
            leading=10, textColor=INK,
        ),
        "logcell": ParagraphStyle(
            "SLLogCell", parent=base["BodyText"], fontName="Helvetica", fontSize=7,
            leading=9, textColor=INK,
        ),
    }


def _utc_label(value: object) -> str:
    """Render an ISO timestamp (naive = UTC) with an explicit UTC label."""
    if value in (None, ""):
        return "—"
    raw = str(value)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return f"{raw} UTC"
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.strftime("%Y-%m-%d %H:%M:%S UTC")


def _table(
    rows: list[list[str]],
    styles: dict[str, ParagraphStyle],
    widths=None,
    *,
    font_size: float = 8,
    padding: float = 3,
    cell_style: str = "cell",
) -> Table:
    data = [[Paragraph(escape(str(cell)), styles[cell_style]) for cell in row] for row in rows]
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), font_size),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d1d5db")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("TOPPADDING", (0, 0), (-1, -1), padding),
                ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
                ("LEFTPADDING", (0, 0), (-1, -1), padding),
                ("RIGHTPADDING", (0, 0), (-1, -1), padding),
            ]
        )
    )
    return table


def _build(elements: list, title: str) -> bytes:
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=title,
        author="SmartLog AI",
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    document.build(elements)
    return buffer.getvalue()


def incident_pdf(incident: dict, logs: list[dict], provider: str | None) -> bytes:
    styles = _styles()
    story: list = [
        Paragraph("SMARTLOG AI · INCIDENT REPORT", styles["eyebrow"]),
        Paragraph(escape(str(incident.get("code", ""))), styles["title"]),
        Paragraph(escape(str(incident.get("title", ""))), styles["body"]),
        Spacer(1, 6),
    ]

    meta = [
        ["Field", "Value"],
        ["Status", incident.get("status", "")],
        ["Severity", incident.get("severity", "")],
        ["Category", incident.get("category", "")],
        ["Services", ", ".join(incident.get("services") or []) or "—"],
        ["Log count", incident.get("log_count", 0)],
        ["Average confidence", f"{float(incident.get('avg_confidence') or 0):.1f}%"],
        ["Window start (UTC)", _utc_label(incident.get("window_start"))],
        ["Window end (UTC)", _utc_label(incident.get("window_end"))],
        ["Origin", incident.get("origin", "")],
        ["Summary provider", provider or "not recorded"],
        ["Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")],
    ]
    story.append(_table(meta, styles, widths=[45 * mm, 120 * mm]))

    offline = bool(provider) and (provider == "mock" or str(provider).endswith("->mock"))
    story.append(
        Paragraph(
            "Root cause (offline mock narrative)" if offline else "Root cause",
            styles["h2"],
        )
    )
    story.append(Paragraph(escape(incident.get("root_cause") or "No root cause stored."), styles["body"]))

    remediation = incident.get("remediation") or []
    story.append(Paragraph("Remediation checklist", styles["h2"]))
    if remediation:
        for item in remediation:
            mark = "x" if item.get("done") else " "
            story.append(Paragraph(f"[{mark}] {escape(str(item.get('text', '')))}", styles["body"]))
    else:
        story.append(Paragraph("No remediation items stored.", styles["small"]))

    story.append(Paragraph(f"Correlated logs ({len(logs)})", styles["h2"]))
    if logs:
        rows = [["Time (UTC)", "Service", "Level", "Category", "Severity", "Log"]]
        for entry in logs[:120]:
            rows.append(
                [
                    str(entry.get("ts", "")).replace("T", " ")[:19],
                    str(entry.get("service", "")),
                    str(entry.get("level", "")),
                    str(entry.get("category") or "—"),
                    str(entry.get("severity") or "—"),
                    str(entry.get("raw_text", ""))[:220],
                ]
            )
        story.append(
            _table(
                rows,
                styles,
                widths=[32 * mm, 20 * mm, 17 * mm, 24 * mm, 17 * mm, 64 * mm],
                font_size=7,
                padding=2,
                cell_style="logcell",
            )
        )
    else:
        story.append(Paragraph("No logs are linked to this incident.", styles["small"]))

    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            "Every number in this report is read from the SmartLog AI database; the PDF is generated server-side.",
            styles["small"],
        )
    )
    return _build(story, f"{incident.get('code', 'incident')} report")


def daily_pdf(
    overview: dict,
    categories: list[dict],
    severity: list[dict],
    *,
    hours: int,
    top_incidents: list[dict],
    generated_at: str,
    incidents_in_window: int | None = None,
) -> bytes:
    styles = _styles()
    story: list = [
        Paragraph("SMARTLOG AI · DAILY OPERATIONS REPORT", styles["eyebrow"]),
        Paragraph(f"Last {hours} hours", styles["title"]),
        Paragraph(f"Generated {escape(generated_at)} · all times UTC", styles["small"]),
        Spacer(1, 6),
    ]

    summary = [
        ["Metric", "Value"],
        ["Logs in window", overview.get("logs_in_window", 0)],
        ["Total logs stored", overview.get("total_logs", 0)],
        ["Average confidence", f"{float(overview.get('avg_confidence') or 0):.1f}%"],
        ["Abstain rate", f"{float(overview.get('abstain_rate') or 0) * 100:.1f}%"],
        ["High / medium / low bands", " / ".join(str((overview.get("bands") or {}).get(b, 0)) for b in ("high", "medium", "low"))],
        ["Incidents (open / total)", f"{overview.get('incidents_open', 0)} / {overview.get('incidents_total', 0)}"],
        ["Open alerts", overview.get("alerts_open", 0)],
    ]
    story.append(_table(summary, styles, widths=[60 * mm, 105 * mm]))
    story.append(
        Paragraph(
            "Confidence, abstain and band figures cover the same window as the log counts above.",
            styles["small"],
        )
    )

    story.append(Paragraph("Categories in window", styles["h2"]))
    if categories:
        rows = [["Category", "Count", "Avg confidence", "Abstained"]]
        for item in categories:
            rows.append(
                [
                    item.get("category", ""),
                    item.get("count", 0),
                    f"{float(item.get('avg_confidence') or 0):.1f}%",
                    item.get("abstained", 0),
                ]
            )
        story.append(_table(rows, styles, widths=[65 * mm, 30 * mm, 40 * mm, 30 * mm]))
    else:
        story.append(Paragraph("No classifications in this window.", styles["small"]))

    story.append(Paragraph("Severity distribution", styles["h2"]))
    rows = [["Severity", "Count"]] + [[item.get("severity", ""), item.get("count", 0)] for item in severity]
    story.append(_table(rows, styles, widths=[80 * mm, 85 * mm]))

    story.append(Paragraph("Top incidents in window", styles["h2"]))
    window_count = len(top_incidents) if incidents_in_window is None else incidents_in_window
    story.append(
        Paragraph(
            f"{window_count} incident(s) in window"
            + (f"; the {len(top_incidents)} largest by log count are listed" if window_count > len(top_incidents) else ""),
            styles["small"],
        )
    )
    if top_incidents:
        rows = [["Code", "Severity", "Status", "Logs", "Title"]]
        for incident in top_incidents:
            rows.append(
                [
                    incident.get("code", ""),
                    incident.get("severity", ""),
                    incident.get("status", ""),
                    incident.get("log_count", 0),
                    incident.get("title", ""),
                ]
            )
        story.append(_table(rows, styles, widths=[22 * mm, 18 * mm, 24 * mm, 14 * mm, 87 * mm]))
    else:
        story.append(Paragraph("No incidents in this window.", styles["small"]))

    return _build(story, f"daily report {hours}h")
