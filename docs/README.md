# MFT-Pro Documentation Index

Official reference library for forensic acquisition and parsing.

## Phase 8.1.4 — Android Messaging Storage Research

| Document | Description |
|----------|-------------|
| [ANDROID_MESSAGING_STORAGE_RESEARCH.md](ANDROID_MESSAGING_STORAGE_RESEARCH.md) | Comprehensive per-application storage research (10 messaging apps) |
| [MESSAGING_DATABASE_REFERENCE.md](MESSAGING_DATABASE_REFERENCE.md) | Database files, tables, WAL, and export formats |
| [CHAT_PARSER_STRATEGY.md](CHAT_PARSER_STRATEGY.md) | Parser pipeline, normalization, timeline, and trail mapping |
| [ANDROID_STORAGE_REFERENCE.md](ANDROID_STORAGE_REFERENCE.md) | Android storage zones, API 29–36, OEM differences |
| [APPLICATION_STORAGE_MATRIX.md](APPLICATION_STORAGE_MATRIX.md) | Master artifact matrix (Public / ADB / Connector / Parser) |

## Phase 8.3 — Production Acquisition Engine

Implementation: `core/acquisition/stage_pipeline.py`, `scheduler.py`, `progress_engine.py`, `adb_cache.py` — see [FORENSIC_ARCHITECTURE.md](../FORENSIC_ARCHITECTURE.md) §4.24.

## Phase 8.2 — WhatsApp Conversation Recovery Engine

Implementation: `core/chat_parser/` — see [FORENSIC_ARCHITECTURE.md](../FORENSIC_ARCHITECTURE.md) §4.23.

## Phase 8.1.5 — Chat Source Intelligence Engine

Implementation: `core/chat_intelligence/` — analyzes acquired evidence and writes `chat_source_report.json` before parsers run. See [FORENSIC_ARCHITECTURE.md](../FORENSIC_ARCHITECTURE.md) §4.22.

## Architecture

See [FORENSIC_ARCHITECTURE.md](../FORENSIC_ARCHITECTURE.md) in the repository root (§4.21–4.22).

## Rules for developers

1. No collector path without a row in `APPLICATION_STORAGE_MATRIX.md`.
2. No parser without an entry in `CHAT_PARSER_STRATEGY.md`.
3. No database assumption without `MESSAGING_DATABASE_REFERENCE.md` validation.
4. Classify all artifacts using codes in `ANDROID_STORAGE_REFERENCE.md`.
