#!/usr/bin/env python3
"""Re-run post-acquisition parsers for one case/device (messaging + browser)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.browser.bootstrap import create_browser_engine
from core.browser.parser_base import ParserContext as BrowserParserContext
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext as MessagingParserContext
from core.utils.binary_validation import is_adb_error_stub, is_sqlite_file


def scrub_invalid_browser_stubs(evidence_root: Path) -> int:
    removed = 0
    for candidate in evidence_root.rglob("History"):
        if not candidate.is_file():
            continue
        if is_adb_error_stub(candidate) or not is_sqlite_file(candidate):
            candidate.unlink(missing_ok=True)
            removed += 1
    return removed


def reindex(case_number: str, device_uid: str, *, db_path: str | None = None) -> None:
    evidence_root = ROOT / "cases" / case_number / "devices" / device_uid / "evidence"
    if not evidence_root.exists():
        raise SystemExit(f"Evidence not found: {evidence_root}")

    removed = scrub_invalid_browser_stubs(evidence_root)
    if removed:
        print(f"Removed {removed} invalid browser History stub(s)")

    db = db_path or str(ROOT / "database" / "mft_evidence.db")
    msg_ctx = MessagingParserContext(
        case_number=case_number,
        device_uid=device_uid,
        evidence_root=str(evidence_root),
    )
    browser_ctx = BrowserParserContext(
        case_number=case_number,
        device_uid=device_uid,
        evidence_root=str(evidence_root),
    )

    messaging = create_messaging_engine(db)
    for parser in messaging.list_registered_parsers():
        result = messaging.execute_parser(parser.app_key, msg_ctx, publish_timeline=False)
        print(
            f"messaging/{parser.app_key}: sources={result.get('sources_processed')} "
            f"new_messages={result.get('new_messages')} warnings={len(result.get('warnings') or [])}"
        )

    browser = create_browser_engine(db)
    for parser in browser.list_registered_parsers():
        result = browser.execute_parser(parser.app_key, browser_ctx, publish_timeline=False)
        print(
            f"browser/{parser.app_key}: sources={result.get('sources_processed')} "
            f"new_artifacts={result.get('new_artifacts')} warnings={len(result.get('warnings') or [])}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-index messaging and browser evidence for a case/device.")
    parser.add_argument("case_number")
    parser.add_argument("device_uid")
    parser.add_argument("--db", dest="db_path", default=None, help="Optional evidence database path")
    args = parser.parse_args()
    reindex(args.case_number, args.device_uid, db_path=args.db_path)


if __name__ == "__main__":
    main()
