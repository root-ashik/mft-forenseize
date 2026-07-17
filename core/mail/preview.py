"""HTML reading-pane builder for forensic mail viewer."""

from __future__ import annotations

import html
import re
from typing import Any, Dict, Optional


def _esc(value: Optional[str]) -> str:
    return html.escape(str(value or ""), quote=True)


def _field_row(label: str, value: Optional[str]) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    return (
        f'<tr><td class="label">{_esc(label)}</td>'
        f'<td class="value">{_esc(text)}</td></tr>'
    )


def build_message_reading_html(payload: Dict[str, Any]) -> str:
    """Render an Outlook/MSG-style reading pane for indexed mail."""
    subject = payload.get("subject") or "(No Subject)"
    sender = payload.get("sender") or ""
    recipients_to = payload.get("recipients_to") or ""
    recipients_cc = payload.get("recipients_cc") or ""
    recipients_bcc = payload.get("recipients_bcc") or ""
    date_utc = payload.get("date_utc") or ""
    message_id = payload.get("message_id_header") or payload.get("message_id") or ""
    body_html = (payload.get("body_html") or "").strip()
    body_plain = (payload.get("body_plain") or "").strip()
    attachments = payload.get("attachments") or []
    source_format = (payload.get("source_format") or "").upper()

    attachment_rows = ""
    for attachment in attachments:
        name = attachment.get("filename") or "attachment"
        mime = attachment.get("mime_type") or ""
        size = attachment.get("size_bytes") or attachment.get("size") or 0
        attachment_rows += (
            f'<li><strong>{_esc(name)}</strong>'
            f' <span class="muted">({_esc(mime)}, {int(size):,} bytes)</span></li>'
        )

    if body_html:
        body_block = f'<div class="body-html">{body_html}</div>'
    elif body_plain:
        body_block = f'<pre class="body-plain">{_esc(body_plain)}</pre>'
    else:
        body_block = '<p class="muted">(No message body)</p>'

    attachment_block = ""
    if attachment_rows:
        attachment_block = f'<div class="attachments"><strong>Attachments</strong><ul>{attachment_rows}</ul></div>'

    meta = f'<span class="badge">{_esc(source_format)}</span>' if source_format else ""

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
body {{
  font-family: "Segoe UI", Arial, sans-serif;
  font-size: 14px;
  color: #1a2433;
  background: #ffffff;
  margin: 0;
  padding: 16px 18px;
}}
.subject {{
  font-size: 20px;
  font-weight: 700;
  margin: 0 0 12px 0;
  color: #0b1f33;
}}
.meta-table {{
  width: 100%;
  border-collapse: collapse;
  margin-bottom: 14px;
}}
.meta-table td {{
  padding: 4px 8px 4px 0;
  vertical-align: top;
}}
.label {{
  width: 72px;
  color: #5c6b7a;
  font-weight: 600;
}}
.value {{
  color: #102033;
}}
.badge {{
  display: inline-block;
  background: #e8eef7;
  color: #2f6df6;
  border-radius: 8px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 700;
  margin-left: 8px;
}}
.divider {{
  border-top: 1px solid #d7e0ea;
  margin: 14px 0 16px 0;
}}
.body-plain {{
  white-space: pre-wrap;
  font-family: Consolas, "Segoe UI", monospace;
  font-size: 13px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px;
}}
.body-html img {{
  max-width: 100%;
}}
.attachments {{
  margin-top: 16px;
  padding: 10px 12px;
  background: #f4f7fb;
  border: 1px solid #d7e0ea;
  border-radius: 8px;
}}
.attachments ul {{
  margin: 8px 0 0 18px;
  padding: 0;
}}
.muted {{
  color: #64748b;
}}
</style>
</head><body>
  <div class="subject">{_esc(subject)}{meta}</div>
  <table class="meta-table">
    {_field_row("From", sender)}
    {_field_row("To", recipients_to)}
    {_field_row("Cc", recipients_cc)}
    {_field_row("Bcc", recipients_bcc)}
    {_field_row("Date", date_utc)}
    {_field_row("Message-ID", message_id)}
  </table>
  <div class="divider"></div>
  {body_block}
  {attachment_block}
</body></html>"""


def sanitize_html_body(fragment: str) -> str:
    """Remove script tags from HTML mail bodies before display."""
    if not fragment:
        return ""
    cleaned = re.sub(r"(?is)<script.*?>.*?</script>", "", fragment)
    cleaned = re.sub(r"(?is)<iframe.*?>.*?</iframe>", "", cleaned)
    return cleaned.strip()
