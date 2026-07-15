"""Export parsed conversations to PDF and Excel."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    from openpyxl import Workbook
except ImportError:  # pragma: no cover
    Workbook = None  # type: ignore


def _require_reportlab():
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("reportlab is not installed. Run: pip install reportlab") from exc
    return colors, A4, ParagraphStyle, getSampleStyleSheet, cm, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _safe_text(value: Any, limit: int = 500) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def _message_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return list(payload.get("messages") or [])


def export_conversation_to_excel(payload: Dict[str, Any], path: Path) -> int:
    if Workbook is None:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Messages"
    conversation = payload.get("conversation") or {}
    sheet.append(["Conversation", conversation.get("conversation_name") or conversation.get("external_conversation_id")])
    sheet.append([])
    headers = ["Timestamp", "Sender", "Type", "Message", "Forwarded", "Edited"]
    sheet.append(headers)
    participants = {row["participant_id"]: row for row in payload.get("participants") or []}
    count = 0
    for message in _message_rows(payload):
        sender = participants.get(message.get("sender_participant_id"), {})
        sender_name = sender.get("display_name") or sender.get("profile_identifier") or "Unknown"
        sheet.append(
            [
                message.get("timestamp_utc"),
                sender_name,
                message.get("message_type"),
                message.get("body"),
                bool(message.get("forwarded_flag")),
                bool(message.get("edited_flag")),
            ]
        )
        count += 1
    workbook.save(path)
    return count


def export_conversations_to_excel(payloads: Iterable[Dict[str, Any]], path: Path) -> int:
    if Workbook is None:
        raise RuntimeError("openpyxl is not installed. Run: pip install openpyxl")
    workbook = Workbook()
    summary = workbook.active
    summary.title = "All Chats"
    summary.append(["Conversation", "External ID", "Type", "Timestamp", "Sender", "Message Type", "Message"])
    total = 0
    for payload in payloads:
        conversation = payload.get("conversation") or {}
        title = conversation.get("conversation_name") or conversation.get("external_conversation_id") or "Chat"
        participants = {row["participant_id"]: row for row in payload.get("participants") or []}
        for message in _message_rows(payload):
            sender = participants.get(message.get("sender_participant_id"), {})
            sender_name = sender.get("display_name") or sender.get("profile_identifier") or "Unknown"
            summary.append(
                [
                    title,
                    conversation.get("external_conversation_id"),
                    conversation.get("conversation_type"),
                    message.get("timestamp_utc"),
                    sender_name,
                    message.get("message_type"),
                    message.get("body"),
                ]
            )
            total += 1
    workbook.save(path)
    return total


def export_conversation_to_pdf(payload: Dict[str, Any], path: Path) -> int:
    colors, A4, ParagraphStyle, getSampleStyleSheet, cm, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle = _require_reportlab()
    conversation = payload.get("conversation") or {}
    title = conversation.get("conversation_name") or conversation.get("external_conversation_id") or "Conversation"
    participants = {row["participant_id"]: row for row in payload.get("participants") or []}
    styles = getSampleStyleSheet()

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    story: List[Any] = [Paragraph(f"<b>{_safe_text(title, 120)}</b>", styles["Heading2"]), Spacer(1, 0.2 * cm)]
    rows = [["Time", "Sender", "Type", "Message"]]
    count = 0
    for message in _message_rows(payload):
        sender = participants.get(message.get("sender_participant_id"), {})
        sender_name = sender.get("display_name") or sender.get("profile_identifier") or "Unknown"
        rows.append(
            [
                _safe_text(message.get("timestamp_utc"), 40),
                _safe_text(sender_name, 60),
                _safe_text(message.get("message_type"), 20),
                _safe_text(message.get("body") or f"[{message.get('message_type')}]", 220),
            ]
        )
        count += 1
    table = Table(rows, repeatRows=1, colWidths=[3.2 * cm, 3.2 * cm, 2.2 * cm, 9.0 * cm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17395C")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#2A3942")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    return count


def export_conversations_to_pdf(payloads: Iterable[Dict[str, Any]], path: Path) -> int:
    colors, A4, ParagraphStyle, getSampleStyleSheet, cm, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle = _require_reportlab()
    styles = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    story: List[Any] = [Paragraph("<b>WhatsApp Conversations Export</b>", styles["Title"]), Spacer(1, 0.4 * cm)]
    total = 0
    for payload in payloads:
        conversation = payload.get("conversation") or {}
        title = conversation.get("conversation_name") or conversation.get("external_conversation_id") or "Conversation"
        participants = {row["participant_id"]: row for row in payload.get("participants") or []}
        story.append(Paragraph(f"<b>{_safe_text(title, 120)}</b>", styles["Heading3"]))
        for message in _message_rows(payload):
            sender = participants.get(message.get("sender_participant_id"), {})
            sender_name = sender.get("display_name") or sender.get("profile_identifier") or "Unknown"
            line = (
                f"<font size='7' color='#6E8198'>{_safe_text(message.get('timestamp_utc'), 40)} · "
                f"{_safe_text(sender_name, 60)}</font><br/>"
                f"{_safe_text(message.get('body') or '[' + str(message.get('message_type')) + ']', 500)}"
            )
            story.append(Paragraph(line, styles["Normal"]))
            story.append(Spacer(1, 0.08 * cm))
            total += 1
        story.append(Spacer(1, 0.25 * cm))
    doc.build(story)
    return total
