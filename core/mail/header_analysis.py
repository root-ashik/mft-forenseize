"""Forensic email header analysis."""

from __future__ import annotations

import html
import re
from email import message_from_string
from typing import Any, Dict, List, Optional


def _header_map(headers_raw: str) -> Dict[str, List[str]]:
    if not headers_raw.strip():
        return {}
    try:
        msg = message_from_string(headers_raw + "\r\n\r\n")
    except Exception:
        msg = None
    result: Dict[str, List[str]] = {}
    if msg is not None:
        for key, value in msg.items():
            result.setdefault(key, []).append(str(value))
        return result
    current_key = ""
    for line in headers_raw.splitlines():
        if not line.strip():
            continue
        if line.startswith((" ", "\t")) and current_key:
            result[current_key][-1] += " " + line.strip()
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            current_key = key.strip()
            result.setdefault(current_key, []).append(value.strip())
    return result


def _first(headers: Dict[str, List[str]], *names: str) -> str:
    for name in names:
        for key, values in headers.items():
            if key.lower() == name.lower() and values:
                return values[0]
    return ""


def _all(headers: Dict[str, List[str]], *names: str) -> List[str]:
    rows: List[str] = []
    for name in names:
        for key, values in headers.items():
            if key.lower() == name.lower():
                rows.extend(values)
    return rows


def _originating_ip(received_values: List[str]) -> str:
    for value in received_values:
        match = re.search(r"\[(\d{1,3}(?:\.\d{1,3}){3})\]", value)
        if match:
            return match.group(1)
        match = re.search(r"by\s+[^\s]+\s+\(([^)]+)\)", value, re.I)
        if match and re.match(r"\d{1,3}(?:\.\d{1,3}){3}", match.group(1)):
            return match.group(1)
    return ""


def analyze_headers(headers_raw: str) -> Dict[str, Any]:
    """Extract forensic header fields for display."""
    headers = _header_map(headers_raw)
    received = _all(headers, "Received")
    x_headers = {k: v for k, v in headers.items() if k.lower().startswith("x-")}
    auth = _first(headers, "Authentication-Results", "ARC-Authentication-Results")
    dkim = _first(headers, "DKIM-Signature")
    spf = ""
    if auth:
        spf_match = re.search(r"spf=(\w+)", auth, re.I)
        if spf_match:
            spf = spf_match.group(1)
    return {
        "return_path": _first(headers, "Return-Path"),
        "received": received,
        "delivered_to": _first(headers, "Delivered-To", "X-Original-To", "Envelope-To"),
        "reply_to": _first(headers, "Reply-To"),
        "message_id": _first(headers, "Message-ID"),
        "dkim": dkim,
        "spf": spf,
        "authentication": auth,
        "mime_version": _first(headers, "MIME-Version"),
        "content_type": _first(headers, "Content-Type"),
        "content_transfer_encoding": _first(headers, "Content-Transfer-Encoding"),
        "originating_ip": _originating_ip(received),
        "x_headers": x_headers,
    }


def build_header_analysis_html(headers_raw: str) -> str:
    analysis = analyze_headers(headers_raw)

    def row(label: str, value: str) -> str:
        if not value:
            return ""
        return f"<tr><td class='label'>{html.escape(label)}</td><td class='value'>{html.escape(value)}</td></tr>"

    received_rows = "".join(
        f"<li>{html.escape(item)}</li>" for item in analysis.get("received") or []
    )
    x_rows = "".join(
        f"<tr><td class='label'>{html.escape(key)}</td><td class='value'>{html.escape('; '.join(values))}</td></tr>"
        for key, values in sorted((analysis.get("x_headers") or {}).items())
    )

    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body {{ font-family: Segoe UI, Arial, sans-serif; font-size: 13px; color: #102033; background: #fff; padding: 14px; }}
table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
.label {{ width: 180px; color: #5c6b7a; font-weight: 600; vertical-align: top; padding: 4px 8px 4px 0; }}
.value {{ color: #102033; padding: 4px 0; word-break: break-word; }}
h3 {{ margin: 16px 0 8px 0; color: #0b1f33; }}
ul {{ margin: 0; padding-left: 18px; }}
</style></head><body>
<h3>Core Headers</h3>
<table>
{row("Return-Path", analysis.get("return_path", ""))}
{row("Delivered-To", analysis.get("delivered_to", ""))}
{row("Reply-To", analysis.get("reply_to", ""))}
{row("Message-ID", analysis.get("message_id", ""))}
{row("MIME-Version", analysis.get("mime_version", ""))}
{row("Content-Type", analysis.get("content_type", ""))}
{row("Encoding", analysis.get("content_transfer_encoding", ""))}
{row("Originating IP", analysis.get("originating_ip", ""))}
{row("SPF", analysis.get("spf", ""))}
</table>
<h3>Authentication</h3>
<table>{row("Authentication-Results", analysis.get("authentication", ""))}{row("DKIM-Signature", analysis.get("dkim", ""))}</table>
<h3>Received Chain</h3>
<ul>{received_rows or "<li>(none)</li>"}</ul>
<h3>X-Headers</h3>
<table>{x_rows or row("", "(none)")}</table>
</body></html>"""
