# Chat Parser Strategy

**Phase 8.1.4 — Parser, normalization, timeline, evidence, and trail mapping blueprint for Phase 8.2+.**

This document defines **how** acquired messaging artifacts become structured evidence. It does not modify the existing Messaging Framework — it guides future work.

**Existing framework (do not redesign):**

- `core/messaging/engine.py` — parser orchestration
- `core/messaging/models.py` — `Conversation`, `Message`, `Attachment`
- `core/messaging/parser_base.py` — `ParserContext`
- `core/messaging/conversation_builder.py` — thread assembly
- Per-app parsers in `core/messaging/parsers/`

---

## 1. Parser pipeline (canonical)

```
Acquired file (evidence/)
    ↓
Source classifier (chat_acquisition / evidence classifier)
    ↓
Format detector (SQLite / JSON export / encrypted)
    ↓
App parser (WhatsAppParser, …)
    ↓
Normalization → Conversation + Message models
    ↓
Evidence DB registration (existing EvidenceManager)
    ↓
Timeline events (existing TimelineEngine)
    ↓
Trail links (existing TrailEngine)
```

**Rule:** Parsers read **only** paths under `evidence_root`. No live ADB or device access in parser stage.

---

## 2. Normalization model

All apps map to shared structures in `core/messaging/models.py`:

### Conversation

| Field | Source (typical) |
|-------|------------------|
| `conversation_id` | App-specific thread/chat/dialog ID |
| `title` | Group name or participant display name |
| `participants` | JID, user ID, phone, username |
| `app_key` | `whatsapp`, `telegram`, … |
| `is_group` | Group/channel flag |
| `last_message_at` | Max message timestamp |

### Message

| Field | Source (typical) |
|-------|------------------|
| `message_id` | App-local `_id` or composite key |
| `conversation_id` | FK to conversation |
| `sender` | Sender JID / user ID |
| `body` | Text content (decrypted/plain) |
| `timestamp` | Unix ms or ISO — normalize to UTC |
| `message_type` | text, image, video, audio, document, call, system, … |
| `attachment_path` | Relative evidence path if media acquired |
| `reply_to_id` | Quoted message |
| `deleted` | Soft-delete flag if detectable |
| `metadata` | JSON blob for app-specific fields |

### Attachment

| Field | Source |
|-------|--------|
| `filename` | Original filename |
| `mime_type` | From DB or extension |
| `evidence_path` | Path in case evidence |
| `sha256` | From evidence index |
| `thumbnail_path` | Optional |

**Phase 8.1 normalizer types** (`core/chat_acquisition/chat_normalizer.py`):

| `source_type` | Parser route |
|---------------|--------------|
| `live_database` | App SQLite parser |
| `backup` | Backup restore plugin (future) or plain SQLite |
| `encrypted_backup` | Catalog only — `parser_ready=false` |
| `exported_chat` | Text/JSON normalizer |
| `media` | Attachment catalog — no message body |
| `preferences` | Metadata parser |
| `metadata` | Connector / inventory |

---

## 3. Per-application parser strategy

### 3.1 WhatsApp / WhatsApp Business

| Artifact | Recommended parser | Priority |
|----------|-------------------|----------|
| `msgstore.db` (plaintext) | `WhatsAppParser` | P0 |
| `wa.db` | `WhatsAppParser` (contacts supplement) | P1 |
| `.crypt*` backup | None — flag encrypted | P2 catalog |
| Media folders | Attachment linker in parser | P0 |
| Chat export `.txt` | `exported_chat` normalizer | P1 |
| `shared_prefs` | Settings metadata | P3 |

**Timeline mapping:**

| Source column | Timeline event type |
|---------------|---------------------|
| `message.timestamp` | `message_sent` / `message_received` |
| `call_log.timestamp` | `voice_call` / `video_call` |
| Media file mtime | `media_shared` (supplement) |

**Evidence mapping:** Each message with `message_media` → link to `evidence/whatsapp_*` path via filename matching.

**Trail mapping:** Conversation trail node; edges to attachments, contacts (`wa.db`), calls.

**Business variant:** Clone parser config with `app_key=whatsapp_business`; reuse schema.

---

### 3.2 Telegram

| Artifact | Parser | Priority |
|----------|--------|----------|
| `cache4.db` | `TelegramParser` | P0 |
| Export JSON/HTML | New `TelegramExportNormalizer` | P1 |
| Media folders | Attachment linker | P0 |
| Secret chat DB | Catalog — encrypted | P2 |

**Timeline:** `messages.date` (Unix) → UTC; channel posts same model.

**Trail:** Dialog → messages → media; link `users` table for participant trails.

---

### 3.3 Signal

| Artifact | Parser | Priority |
|----------|--------|----------|
| Plaintext `signal.db` | `SignalParser` | P0 |
| Encrypted `signal.db` | Catalog only | — |
| `attachments/` (sandbox copy) | Attachment catalog | P1 |
| Local backup | Encrypted — catalog | P2 |

**Timeline:** `message.date_sent` / `date_received` aliases.

**Trail:** Thread → recipient → attachment.

**Limitations (document in report):** Disappearing messages, sealed sender — no content recovery.

---

### 3.4 Facebook Messenger

| Artifact | Parser | Priority |
|----------|--------|----------|
| `threads_db2` | `MessengerParser` | P0 |
| `messenger.db` / `inbox.db` | `MessengerParser` (fallback) | P1 |
| Media | Attachment linker | P0 |

**Timeline:** Message timestamp columns (alias resolution required).

**Trail:** Thread participants → attachments.

---

### 3.5 Instagram Direct

| Artifact | Parser | Priority |
|----------|--------|----------|
| `direct.db` | `InstagramParser` | P0 |
| Shared post/reel/story refs | Timeline supplements | P1 |
| Media | Attachment linker | P0 |

**Timeline:** Message timestamp + `shared_*` content events.

**Trail:** Direct thread → shared content → evidence media.

---

### 3.6 LINE (planned)

| Artifact | Parser | Priority |
|----------|--------|----------|
| `naver_line` DB | `LineParser` (new) | P0 — after schema research |
| Stickers | Media catalog | P2 |
| LINE export | JSON normalizer | P1 |

**Timeline:** TBD after schema validation.

---

### 3.7 Viber (planned)

| Artifact | Parser | Priority |
|----------|--------|----------|
| `viber_messages` | `ViberParser` (new) | P0 |
| Public media | Attachment linker | P0 |

---

### 3.8 Discord (planned)

| Artifact | Parser | Priority |
|----------|--------|----------|
| GDPR `messages.json` | `DiscordExportParser` (new) | **P0 recommended** |
| Local Room DB | `DiscordParser` (new) | P2 — partial cache |
| CDN cache files | Media catalog | P1 |

**Timeline:** Discord snowflake ID → timestamp conversion.

**Trail:** Guild → channel → message → attachment.

---

### 3.9 WeChat (planned)

| Artifact | Parser | Priority |
|----------|--------|----------|
| `EnMicroMsg.db` decrypted | `WeChatParser` (new) | P0 — only if lawful decryption |
| Public saved media | Media catalog | P1 |
| `SnsMicroMsg.db` | Moments parser | P2 |

**Timeline:** Message `createTime` (after decryption research).

**Do not implement** decryption bypass in core product without legal review.

---

## 4. Partial acquisition strategies

When only media is acquired (no DB):

| Strategy | Output | Confidence |
|----------|--------|------------|
| **Media-only catalog** | Files + hashes + EXIF | Low — no message text |
| **Filename correlation** | Link `IMG-20240101-WA0001.jpg` to WhatsApp naming convention | Medium |
| **Export merge** | User TXT export + media folder | High for exported period |
| **Database + media** | Full parse | High |

Chat Acquisition Center (`core/chat_acquisition/`) scores capability and recommends path in `chat_capability.py`.

---

## 5. Timeline integration

**Do not modify TimelineEngine.** Emit events through existing parser hooks:

```python
# Pattern used by messaging parsers today
engine.execute_parser(app_key, context, publish_timeline=True)
```

### Event type registry (messaging)

| Event type | Description |
|------------|-------------|
| `message_sent` | Outgoing message |
| `message_received` | Incoming message |
| `media_shared` | Attachment without parseable text |
| `voice_call` | Call metadata |
| `video_call` | Video call metadata |
| `group_join` | System message |
| `message_deleted` | Deletion marker if present |

### Timestamp rules

1. Store UTC in timeline.
2. Preserve original timezone offset in `metadata` if app provides it.
3. Invalid timestamps → `null` + diagnostic flag.

---

## 6. Evidence mapping

| Layer | Mapping |
|-------|---------|
| **Evidence index** | One row per acquired file (existing) |
| **Evidence DB** | `EvidenceManager.register_file` during acquisition |
| **Message → evidence** | Parser sets `attachment_path` to relative evidence path |
| **Hash verification** | Parser must use SHA-256 from evidence index, not re-hash ad hoc |

---

## 7. Trail integration

**Do not modify TrailEngine.** Trails built post-acquisition via `core/trail/engine.py`.

| Trail node type | Source |
|-----------------|--------|
| `conversation` | Normalized thread |
| `participant` | User/JID/phone |
| `message` | Individual message |
| `attachment` | Media file |
| `call` | Call log entry |

Edges: `participant → message`, `message → attachment`, `conversation → participant`.

---

## 8. Parser readiness flags

Each normalized source should emit:

| Flag | Meaning |
|------|---------|
| `parser_ready=true` | Plaintext parse attempted |
| `parser_ready=false` | Encrypted, missing, or unsupported |
| `partial=true` | Some tables missing |
| `messages_recovered=N` | Count |
| `schema_version` | App DB user_version |

Store in `{app}_acquisition.json` and acquisition summary.

---

## 9. Testing strategy (Phase 8.2+)

1. **Sanitized fixtures** — real device dumps stripped of PII in `tests/fixtures/messaging/{app}/`
2. **Schema drift tests** — alias resolution for renamed tables
3. **Encrypted sample** — parser returns `parser_ready=false`
4. **Media-only sample** — catalog without crash
5. **Export normalizer** — TXT/JSON golden files

---

## 10. Implementation order (recommended)

| Phase | Apps | Deliverable |
|-------|------|-------------|
| 8.2a | WhatsApp Business | Activate config + validate paths |
| **8.2** | **WhatsApp Conversation Recovery** | **`core/chat_parser/` — implemented** |
| 8.2b | Telegram export normalizer | GDPR-style JSON |
| 8.2c | LINE | Config + schema + parser |
| 8.2d | Viber | Config + schema + parser |
| 8.2e | Discord | Export parser first |
| 8.2f | WeChat | Media catalog + research gate for DB |

---

---

## 11. Phase 8.2 — WhatsApp Conversation Recovery Engine (implemented)

**Package:** `core/chat_parser/`  
**Entry point:** `WhatsAppConversationEngine.recover()`

### Pipeline

```
chat_source_report.json + evidence_index.json
    ↓
normalizer.load_recovery_artifacts()  (source-agnostic)
    ↓
WhatsAppConversationBuilder (SQLite / export adapters)
    ↓
message_builder + attachment_builder + evidence_mapper
    ↓
ParsedMessagingData
    ↓
MessagingEngine.store_parsed_data()  (existing ConversationBuilder)
    ↓
MessagingEngine.publish_timeline_events()  (existing Timeline)
```

### Recovery strategy

| Acquired source | Action | Fabrication policy |
|-----------------|--------|-------------------|
| Plaintext SQLite | Full conversation rebuild | Messages from DB rows only |
| SQLite + WAL | Same (WAL sidecar indexed) | No inferred deleted content |
| Export TXT | Parse explicit lines | No gap filling |
| Encrypted backup | Skip with warning | Never decrypt |
| Media only | Catalog / link only | No conversation text invented |
| Status media | Metadata catalog | `status_builder` — no chat fabrication |

### Deletion indicators

`Recovered`, `Present`, `Missing`, `Gap`, `Backup Only`, `WAL Candidate`, `Unknown` — stored in message metadata; never used to invent body text.

### Timeline mapping (Phase 8.2)

| Event | Source |
|-------|--------|
| `message_sent` / `message_received` | Message row |
| `message_reply` | `quoted_row_id` |
| `message_forwarded` | `forwarded` flag |
| `attachment_added` | Media attachment linked |
| `group_created` | Group chat row |
| `participant_joined` / `participant_left` | Group participants |
| `call_started` / `call_ended` / `call_missed` | Call log |
| `status_updated` | Status media catalog only |

### Evidence mapping

Every message stores: `evidence_id`, `source_file`, `sha256`, `acquisition_method`, `original_artifact` in metadata when available from evidence index.

---

*Last updated: Phase 8.2 — WhatsApp Conversation Recovery Engine.*
