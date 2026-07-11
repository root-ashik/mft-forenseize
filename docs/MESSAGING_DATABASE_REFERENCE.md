# Messaging Database Reference

**Phase 8.1.4 — Database and structured file inventory for Android messaging applications.**

All paths below are **on-device** locations. MFT-Pro parsers operate on **acquired copies** under `{case}/devices/{device}/evidence/`.

**Validation rule:** Before parsing, verify SQLite magic header (`SQLite format 3\0`). If header invalid or `crypt` in filename → mark `parser_ready=false`.

---

## Format legend

| Symbol | Meaning |
|--------|---------|
| ✓ | Required table for parser |
| ○ | Optional — enhances coverage |
| — | Not applicable / not researched |

---

## 1. WhatsApp (`com.whatsapp` / `com.whatsapp.w4b`)

### Primary databases

| File | Location (authoritative) | Public copy path | Format | Encrypted |
|------|-------------------------|------------------|--------|-----------|
| `msgstore.db` | `/data/data/{pkg}/databases/` | `…/WhatsApp/Databases/` | SQLite | No (live); backup `.crypt*` yes |
| `wa.db` | Same | Same | SQLite | No |
| `msgstore.db.crypt12` | Public backup | `…/Databases/` | Binary | Yes |
| `msgstore.db.crypt14` | Public backup | `…/Databases/` | Binary | Yes |
| `msgstore.db.crypt15` | Public backup | `…/Databases/` | Binary | Yes |

### Sidecar files

| File | Purpose |
|------|---------|
| `msgstore.db-wal` | Write-ahead log — may contain recent messages |
| `msgstore.db-shm` | Shared memory |
| `msgstore.db-journal` | Rollback journal (legacy) |
| `wa.db-wal`, `wa.db-shm` | Same for contacts DB |

### `msgstore.db` tables (MFT-Pro schema)

| Table | Role | Required |
|-------|------|----------|
| `message` | Chat messages | ✓ |
| `chat` | Conversation metadata | ○ |
| `jid` | JIDs / identifiers | ○ |
| `group_participants` | Group membership | ○ |
| `call_log` | Voice/video calls | ○ |
| `message_reactions` / `message_reaction` | Reactions | ○ |
| `receipt_user` | Read receipts | ○ |
| `message_poll` / `message_poll_option` | Polls | ○ |
| `message_vcard` | Contact cards | ○ |
| `message_location` | Shared locations | ○ |
| `message_media` | Media linkage | ○ |
| `parent_group` / `community_chat` | Communities | ○ |

**Schema module:** `core/messaging/parsers/whatsapp_schema.py`  
**Reader:** `core/messaging/parsers/whatsapp_db_reader.py`  
**Version ceiling:** `SUPPORTED_USER_VERSION_MAX = 50`

### Other structured files

| File | Format | Content |
|------|--------|---------|
| `shared_prefs/*.xml` | XML | Settings, registration flags |
| `ChatStorage.sqlite` | SQLite | iOS only — N/A Android |

---

## 2. WhatsApp Business (`com.whatsapp.w4b`)

Identical database inventory to §1 with package prefix `com.whatsapp.w4b` and media folder `WhatsApp Business`.

---

## 3. Telegram (`org.telegram.messenger`)

### Primary databases

| File | Location | Format | Notes |
|------|----------|--------|-------|
| `cache4.db` | `/data/data/{pkg}/files/` (account dirs) | SQLite | Primary parser target |
| `maincache.db` | Sandbox | SQLite | Alternate name |
| `telegram.db` | Sandbox | SQLite | Legacy |

### Sidecars

`cache4.db-wal`, `cache4.db-shm` — always acquire alongside main DB when present.

### `cache4.db` tables

| Table | Aliases | Required |
|-------|---------|----------|
| Messages | `messages`, `messages_v2` | ✓ |
| Dialogs | `dialogs`, `chat_settings` | ○ |
| Users | `users`, `user_settings` | ○ |
| Chats | `chats` | ○ |
| Media | `message_media` | ○ |
| Reactions | `message_reactions` | ○ |
| Polls | `message_polls`, `poll_options` | ○ |
| Locations | `message_locations` | ○ |
| Participants | `chat_participants`, `participants` | ○ |
| Calls | `calls` | ○ |

**Schema module:** `core/messaging/parsers/telegram_schema.py`  
**Version ceiling:** `SUPPORTED_USER_VERSION_MAX = 200`  
**Note:** Media type integer codes vary by Telegram app version.

### Export bundles

| Source | Format | Contents |
|--------|--------|----------|
| Settings → Export Telegram data | JSON + HTML + files | Full account export (investigator-supplied) |

---

## 4. Signal (`org.thoughtcrime.securesms`)

### Primary databases

| File | Location | Format | Encrypted |
|------|----------|--------|-----------|
| `signal.db` | `/data/data/{pkg}/databases/` | SQLite/SQLCipher | Often yes (modern) |
| `database.db` | Sandbox | SQLite | Version dependent |

### Sidecars

`signal.db-wal`, `signal.db-shm`

### Tables (aliases supported)

| Concept | Table aliases | Required |
|---------|---------------|----------|
| Messages | `message`, `sms`, `messages` | ✓ |
| Threads | `thread`, `threads` | ○ |
| Recipients | `recipient`, `recipients` | ○ |
| Attachments | `attachment` | ○ |
| Reactions | `message_reactions` | ○ |
| Locations | `message_locations` | ○ |
| Groups | `group_membership` | ○ |
| Calls | `calls` | ○ |

**Schema module:** `core/messaging/parsers/signal_schema.py`  
**Policy:** Encrypted DB → refuse parse; no key recovery in MFT-Pro core.

### Backup files

Local encrypted backup — protobuf + AES; stored in `Download/Signal/` when user creates backup.

---

## 5. Facebook Messenger (`com.facebook.orca`)

### Primary databases

| File | Location | Format |
|------|----------|--------|
| `threads_db2` | `/data/data/{pkg}/databases/` | SQLite (no `.db` suffix) |
| `messenger.db` | Sandbox | SQLite |
| `inbox.db` | Sandbox | SQLite |
| `database.db` | Sandbox | SQLite |

### Tables

| Concept | Aliases | Required |
|---------|---------|----------|
| Threads | `threads`, `thread` | ✓ |
| Messages | `messages`, `message` | ✓ |
| Participants | `participants`, `thread_participants`, `members` | ○ |
| Attachments | `attachments` | ○ |
| Reactions | `message_reactions` | ○ |
| Locations | `message_locations` | ○ |
| Calls | `calls` | ○ |
| Contacts | `contacts` | ○ |

**Schema module:** `core/messaging/parsers/messenger_schema.py`

---

## 6. Instagram Direct (`com.instagram.android`)

### Primary databases

| File | Location | Format |
|------|----------|--------|
| `direct.db` | `/data/data/{pkg}/databases/` | SQLite |
| `instagram.db` | Sandbox | SQLite |
| `database.db` | Sandbox | SQLite |

### Tables

| Concept | Aliases | Required |
|---------|---------|----------|
| Threads | `threads`, `thread`, `direct_threads` | ✓ |
| Messages | `messages`, `message`, `direct_messages` | ✓ |
| Participants | `participants`, `thread_participants`, `members` | ○ |
| Recipients | `recipients`, `users` | ○ |
| Attachments | `attachments` | ○ |
| Reactions | `message_reactions` | ○ |
| Locations | `message_locations` | ○ |

**Shared content types (non-table):** `shared_post`, `shared_reel`, `shared_story`

**Schema module:** `core/messaging/parsers/instagram_schema.py`

---

## 7. LINE (`jp.naver.line.android`) — research

### Expected databases (validate on device)

| File | Location | Format | MFT-Pro parser |
|------|----------|--------|----------------|
| `naver_line` | `/data/data/jp.naver.line.android/databases/` | SQLite | Planned |
| `line.sqlite` | Sandbox | SQLite | Reported on some versions |
| Sticker DBs | `/files/` | SQLite / binary | Planned |

### Structured files

| File | Format |
|------|--------|
| `shared_prefs/*.xml` | XML preferences |
| LINE Keep data | Proprietary / encrypted |

**Status:** Table names **unknown** — requires Phase 8.2 device research pass.

---

## 8. Viber (`com.viber.voip`) — research

### Expected databases

| File | Location | Format |
|------|----------|--------|
| `viber_messages` | `/data/data/com.viber.voip/databases/` | SQLite |
| `viber_db` | Sandbox | SQLite |
| `data.db` | Sandbox | SQLite (legacy) |

**Status:** Schema **unknown** — document after validation.

---

## 9. Discord (`com.discord`) — research

### Local stores

| File / store | Location | Format |
|--------------|----------|--------|
| Room / SQLite cache | `/data/data/com.discord/databases/` | SQLite |
| LevelDB / JSON caches | `/files/` | JSON / binary |
| Media cache | `/cache/` | Binary |

Discord GDPR export (off-device):

| File | Format |
|------|--------|
| `messages.json` | JSON (per channel) |
| `account/user.json` | JSON |
| Attachments folder | Media files |

**Primary parser recommendation:** GDPR export JSON, not local cache.

---

## 10. WeChat (`com.tencent.mm`) — research

### Primary databases

| File | Location | Format | Encrypted |
|------|----------|--------|-----------|
| `EnMicroMsg.db` | `…/MicroMsg/{hash}/` | SQLCipher | **Yes** |
| `WxFileIndex.db` | Same tree | SQLite | Partial |
| `SnsMicroMsg.db` | Same tree | SQLCipher | Moments feed |

### Key material

| Item | Location | Access |
|------|----------|--------|
| `auth_info_key_prefs` | `shared_prefs/` | Sandbox |
| `system_config_prefs` | `shared_prefs/` | Sandbox |
| UIN / IMEI-derived keys | Internal | Root only |

**MFT-Pro stance:** Catalog encrypted DB; do not parse without validated lawful decryption workflow.

---

## WAL recovery guidance

| Condition | Action |
|-----------|--------|
| Main `.db` + `.db-wal` acquired | Parser should open DB read-only; SQLite auto-reads WAL if present |
| WAL only | Attempt `sqlite3 file.db "PRAGMA wal_checkpoint"` on copy — forensic caution |
| SHM only | Insufficient — document as incomplete |

MFT-Pro capability scan probes WAL/SHM sidecars for WhatsApp public database copies.

---

## Database discovery priority (collectors)

1. Public copies on shared storage (if any)
2. Investigator-supplied exports
3. Connector-exported metadata (not DB)
4. Sandbox copies via root/agent (future)

Never assume (3) or (4) without explicit acquisition path success.

---

## Schema maintenance

When updating schemas:

1. Increment `SUPPORTED_USER_VERSION_MAX` after validation.
2. Add table/column **aliases** — never rename existing mappings.
3. Update this document and `APPLICATION_STORAGE_MATRIX.md` in the same commit.
4. Add regression test with sanitized sample DB in `tests/fixtures/messaging/`.

---

*Last updated: Phase 8.1.4 — Messaging Database Reference.*
