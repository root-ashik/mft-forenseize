# Android Messaging Storage Research

**Phase 8.1.4 — Knowledge base for Phase 8.2+ chat acquisition and parsing.**

| Property | Value |
|----------|-------|
| **Status** | Research / documentation only — no acquisition code in this phase |
| **Scope** | WhatsApp, WhatsApp Business, Telegram, Signal, Messenger, Instagram Direct, LINE, Viber, Discord, WeChat |
| **Audience** | Collector authors, parser authors, investigators |
| **Companion docs** | `MESSAGING_DATABASE_REFERENCE.md`, `CHAT_PARSER_STRATEGY.md`, `ANDROID_STORAGE_REFERENCE.md`, `APPLICATION_STORAGE_MATRIX.md` |

---

## Executive summary

Modern Android messaging applications store **authoritative chat databases inside the app sandbox** (`/data/data/{package}/`). Standard ADB acquisition without root or a privileged forensic agent therefore yields:

1. **Public media** (images, videos, voice notes, documents) under scoped or legacy external paths — **usually accessible**.
2. **Occasional database copies** on shared storage (WhatsApp `Databases/`, Telegram exports) — **sometimes accessible**.
3. **Live SQLite stores, attachment indexes, encryption keys** — **sandbox restricted / root only**.
4. **User-initiated exports** — **accessible when investigator obtains them lawfully**.

MFT-Pro's current messaging framework (Phase 5–8.1) implements collectors and parsers for **WhatsApp, Telegram, Signal, Facebook Messenger, and Instagram Direct**. This research extends the knowledge base to **WhatsApp Business** (configured, inactive) and **LINE, Viber, Discord, WeChat** (future targets).

---

## Research methodology

1. **Codebase audit** — `core/messaging/*_config.py`, `core/acquisition/*_collector.py`, `core/chat_acquisition/`, parser schemas.
2. **AOSP scoped-storage documentation** — Android 10–15 storage behavior.
3. **Public forensic literature** — Cellebrite, Magnet, Oxygen, academic papers, app reverse-engineering notes (package names, path conventions).
4. **Explicit gaps** — Items marked **Unknown** require validation on physical test devices before collector implementation.

**Disclaimer:** App vendors change storage layouts without notice. Paths below are **best-known layouts** as of 2026-Q3. Always probe multiple candidates (see `media_candidate_paths()` pattern in WhatsApp config).

---

# Application research profiles

---

## 1. WhatsApp Messenger

### 1.1 Package information

| Field | Value |
|-------|-------|
| **Primary package** | `com.whatsapp` |
| **Business variant** | `com.whatsapp.w4b` (see §2) |
| **Min Android** | API 21+ (varies by app version) |
| **MFT-Pro `app_key`** | `whatsapp` |
| **MFT-Pro status** | Active collector + parser |

### 1.2 Storage layout

| Category | Paths |
|----------|-------|
| **Public — scoped media** | `/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media/{subfolder}/` |
| **Public — legacy media** | `/storage/emulated/0/WhatsApp/Media/{subfolder}/` |
| **Public — databases (copies)** | `…/Android/media/com.whatsapp/WhatsApp/Databases/`, `…/WhatsApp/Databases/` |
| **Public — backups** | `…/WhatsApp/Backups/`, `…/Android/media/com.whatsapp/Backups/` |
| **Public — status** | `…/Media/.Statuses/`, `…/WhatsApp Status/` |
| **Private — live DB** | `/data/data/com.whatsapp/databases/msgstore.db`, `wa.db` |
| **Private — prefs** | `/data/data/com.whatsapp/shared_prefs/` |
| **Private — files** | `/data/data/com.whatsapp/files/` (keys, crash logs) |
| **Cache** | `/data/data/com.whatsapp/cache/` |
| **Logs** | Public: `…/Media/Logs/`; Private: `/data/data/com.whatsapp/files/logs/` |

**Media subfolders:** WhatsApp Images, WhatsApp Video, WhatsApp Documents, WhatsApp Voice Notes, WhatsApp Audio, WhatsApp Animated Gifs, Stickers, WhatsApp Profile Photos, Wall Paper.

### 1.3 Artifact inventory

| Artifact | Present | Primary location | Parser support |
|----------|---------|------------------|----------------|
| Messages | Yes | `msgstore.db` (sandbox) | Yes (acquired copy) |
| Media | Yes | Media subfolders | Catalog + hash |
| Voice notes | Yes | WhatsApp Voice Notes | Catalog |
| Documents | Yes | WhatsApp Documents | Catalog |
| Calls | Yes | `call_log` table | Partial |
| Contacts | Yes | `wa.db` | Partial |
| Groups | Yes | `chat`, `group_participants` | Yes |
| Status/Stories | Yes | `.Statuses` folder | Media only |
| Avatars | Yes | Profile Photos | Catalog |
| Notifications | Indirect | System notification log | Connector / system |
| Settings | Yes | `shared_prefs` (sandbox) | Restricted |
| Backups | Yes | `.crypt12/14/15` | Discover only |

### 1.4 Database inventory

See `MESSAGING_DATABASE_REFERENCE.md` § WhatsApp.

### 1.5 Android access classification

| Artifact | Classification |
|----------|----------------|
| Media folders | `adb_accessible` / `shared_storage` |
| Public `Databases/` copy | `adb_accessible` (if user enabled backup to local storage) |
| Live `msgstore.db` | `sandbox_restricted` |
| `.crypt*` backups | `adb_accessible` (file present); content `app_permission` (encrypted) |
| `shared_prefs` | `sandbox_restricted` |

### 1.6 Android version differences

| API | Effect |
|-----|--------|
| 29 | Scoped media path preferred |
| 30+ | `Android/data/com.whatsapp/` blocked to ADB; rely on `Android/media/` |
| 33+ | Partial media access may omit some folders from app view |

### 1.7 Vendor differences

Samsung Dual Messenger may install second instance with separate storage under different user or clone path — inventory both.

### 1.8 Lawful acquisition methods

- ADB pull of media + public database copies
- Investigator-local `.crypt` backup (encrypted — document only unless decrypted lawfully)
- Chat export (Settings → Chats → Export chat) → `exported_chat` normalizer
- Future: root/agent for live `msgstore.db`

### 1.9 Parser strategy

See `CHAT_PARSER_STRATEGY.md` § WhatsApp. Timeline: message timestamp → `timeline_events`; trails: conversation + attachment links.

---

## 2. WhatsApp Business

### 2.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `com.whatsapp.w4b` |
| **MFT-Pro `app_key`** | `whatsapp_business` |
| **MFT-Pro status** | Configured; **`active=False`** |

### 2.2 Storage layout

Identical to WhatsApp with **`WhatsApp Business`** as media folder name:

- `/storage/emulated/0/Android/media/com.whatsapp.w4b/WhatsApp Business/Media/…`
- `/storage/emulated/0/WhatsApp Business/…`
- Sandbox: `/data/data/com.whatsapp.w4b/databases/msgstore.db`

### 2.3–2.9

Same artifact, database, access, and parser strategy as WhatsApp (§1). Business-specific labels and catalog entries should use `app_key=whatsapp_business`.

**Activation checklist for Phase 8.2:** Set `active=True` in `whatsapp_config.py`; extend Phase 8.1 `chat_source_detector` probes; validate on Business test device.

---

## 3. Telegram

### 3.1 Package information

| Field | Value |
|-------|-------|
| **Primary package** | `org.telegram.messenger` |
| **Alternate** | `org.thunderdog.challegram` (Telegram X — inactive in MFT-Pro) |
| **MFT-Pro `app_key`** | `telegram` |
| **MFT-Pro status** | Active collector + parser |

### 3.2 Storage layout

| Category | Paths |
|----------|-------|
| **Public media** | `…/Android/media/org.telegram.messenger/Telegram/Telegram {Images,Video,Documents,Audio,Voice Messages,…}/` |
| **Legacy media** | `…/Telegram/{subfolder}/` |
| **Public DB copies** | `…/Telegram/Databases/` (uncommon; depends on version) |
| **Cache** | `…/Telegram/Cache/`, sandbox `/data/data/…/cache/` |
| **Exports** | `…/Download/Telegram/`, `…/Documents/Telegram/`, `…/Telegram/Export/` |
| **Private live data** | `/data/data/org.telegram.messenger/files/` (account folders, tdata-style caches), `/databases/` |

Telegram uses **multi-account directory layouts** under `files/` (e.g. `account0`, `account1`) on many versions — **version dependent**.

### 3.3 Artifact inventory

| Artifact | Present | Notes |
|----------|---------|-------|
| Messages | Yes | `cache4.db` / account databases (sandbox) |
| Media | Yes | Public folders + sandbox file references |
| Secret chats | Yes | Separate encryption; **not decryptable** without keys in sandbox |
| Groups/channels | Yes | DB dialogs |
| Stickers | Yes | Cache + media |
| Calls | Partial | DB tables vary by version |

### 3.4–3.5

Database details: `MESSAGING_DATABASE_REFERENCE.md` § Telegram.  
Access: media `adb_accessible`; live DB `sandbox_restricted`.

### 3.6 Android version differences

Telegram aggressively adopts scoped storage; legacy `Telegram/` root persists on upgraded phones.

### 3.8 Lawful acquisition methods

- ADB media + export folders
- In-app "Export Telegram data" (Settings) — JSON + files; **investigator-supplied**
- Desktop session export (out of band)

### 3.9 Parser strategy

`TelegramParser` via `cache4.db` when plaintext SQLite acquired. Media type codes **vary by app version** — schema uses aliases.

---

## 4. Signal

### 4.1 Package information

| Field | Value |
|-------|-------|
| **Primary package** | `org.thoughtcrime.securesms` |
| **Variant** | `org.signal.app` (inactive) |
| **MFT-Pro `app_key`** | `signal` |
| **MFT-Pro status** | Active collector + parser |

### 4.2 Storage layout

| Category | Paths |
|----------|-------|
| **Public media** | `…/Android/media/org.thoughtcrime.securesms/Signal/…` |
| **Legacy** | `…/Signal/…` |
| **Backups** | `…/Download/Signal/`, `…/Documents/Signal/` |
| **Private DB** | `/data/data/org.thoughtcrime.securesms/databases/signal.db` |
| **Private attachments** | `/data/data/…/files/attachments/` |
| **Avatars** | `/files/avatars/` (sandbox); public `Signal Avatars` mirror |

Signal **encrypts local database** on modern versions (SQLCipher-style) — acquired file may not be plaintext SQLite.

### 4.3 Artifact inventory

Messages, media, voice, groups, calls (partial). Disappearing messages may be **deleted from DB** after TTL.

### 4.5 Access classification

| Artifact | Classification |
|----------|----------------|
| Media | `adb_accessible` |
| `signal.db` (sandbox) | `sandbox_restricted` |
| Encrypted DB header | `root_only` for decryption keys |
| Local backup export | `adb_accessible`; encrypted content |

**MFT-Pro policy (FORENSIC §4.9):** No security bypass; encrypted DB → catalog + `parser_ready=false`.

---

## 5. Facebook Messenger

### 5.1 Package information

| Field | Value |
|-------|-------|
| **Primary package** | `com.facebook.orca` |
| **Lite variant** | `com.facebook.lite` (inactive) |
| **MFT-Pro `app_key`** | `messenger` |

### 5.2 Storage layout

| Category | Paths |
|----------|-------|
| **Public media** | `…/Android/media/com.facebook.orca/Messenger/…` |
| **Attachments** | `…/Messenger Attachments/` |
| **Private DB** | `/data/data/com.facebook.orca/databases/threads_db2`, `messenger.db`, `inbox.db` |
| **Private files** | `/files/attachments/`, `/files/avatars/` |

Facebook frequently uses **proprietary DB formats** and multiple database files; schema varies by app version.

### 5.3–5.9

Artifacts: messages, media, reactions, calls (partial), contacts.  
Access: media public; DB sandbox.  
Parser: `MessengerParser` with thread/message alias tables.

---

## 6. Instagram Direct

### 6.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `com.instagram.android` |
| **Lite** | `com.instagram.lite` (inactive) |
| **MFT-Pro `app_key`** | `instagram` |

### 6.2 Storage layout

| Category | Paths |
|----------|-------|
| **Public media** | `…/Android/media/com.instagram.android/Instagram/…`, Direct subfolder |
| **Private DB** | `/data/data/com.instagram.android/databases/direct.db`, `instagram.db` |
| **Shared content** | Reels/posts/stories referenced in messages — metadata in DB |

Direct messages share Instagram's sandbox with main app; **no separate package** for DMs.

### 6.5 Access

Media: `adb_accessible`. `direct.db`: `sandbox_restricted`.

### 6.9 Parser

`InstagramParser`; timeline supplements for `shared_post`, `shared_reel`, `shared_story`.

---

## 7. LINE

### 7.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `jp.naver.line.android` |
| **Regional variants** | `com.linecorp.line` (legacy), Lite editions — **verify per device** |
| **MFT-Pro status** | **Not implemented** — research only |

### 7.2 Storage layout

| Category | Paths (best-known) |
|----------|-------------------|
| **Public media** | `…/Android/media/jp.naver.line.android/LINE/` (API 29+) |
| **Legacy** | `…/LINE/` |
| **Private DB** | `/data/data/jp.naver.line.android/databases/naver_line` (name varies) |
| **Private storage** | `/data/data/…/files/` (stickers, caches) |
| **Backup** | LINE Keep / chat backup to cloud — encrypted; investigator-provided only |

### 7.3 Artifact inventory

Messages, stickers, albums, voice calls (metadata), groups, timeline-style posts (LINE VOOM — separate from 1:1 chat).

### 7.5 Access classification

| Artifact | Classification |
|----------|----------------|
| Saved media | `adb_accessible` / `shared_storage` |
| Live DB | `sandbox_restricted` |
| Keep backup | `unknown` (encrypted) |

### 7.8 Lawful acquisition

- ADB media pull
- LINE "Backup and transfer chat history" (device-to-device QR) — requires active session; document as **investigator-operated export**
- Cloud backup — credentials required

### 7.9 Parser strategy (planned)

Recommend new `line_config.py` + schema discovery on test device. Normalization model: align with `Conversation` / `Message` in `core/messaging/models.py`. Timeline: message `created_time` column (name TBD on research device).

---

## 8. Viber

### 8.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `com.viber.voip` |
| **MFT-Pro status** | **Not implemented** |

### 8.2 Storage layout

| Category | Paths (best-known) |
|----------|-------------------|
| **Public** | `…/Viber/`, `…/Android/media/com.viber.voip/Viber/` |
| **Private DB** | `/data/data/com.viber.voip/databases/viber_messages`, `viber_db` |
| **Media** | `…/Viber Images/`, `Viber Videos/`, `Viber Documents/` |

### 7.3 Artifacts

Messages, media, calls, communities (groups), stickers.

### 8.5 Access

Media: usually `adb_accessible`. DB: `sandbox_restricted`.  
Viber Out call logs may be partial in local DB.

### 8.9 Parser strategy (planned)

Requires schema research — Viber has migrated DB formats across major versions. Use alias-based schema similar to Messenger.

---

## 9. Discord

### 9.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `com.discord` |
| **MFT-Pro status** | **Not implemented** |

### 9.2 Storage layout

| Category | Paths (best-known) |
|----------|-------------------|
| **Private** | `/data/data/com.discord/` — primary data store |
| **Cache** | `/cache/` (images, CDN assets) |
| **Public downloads** | `…/Download/` (user-saved attachments) |
| **Scoped media** | `…/Android/media/com.discord/Discord/` (version dependent) |

Discord is **online-first**; local cache holds partial message history (recent channels, media cache). Full history **not guaranteed** locally.

### 9.3 Artifacts

Messages (partial cache), attachments, user avatars, guild metadata (JSON caches).

### 9.5 Access

Most valuable data: **`sandbox_restricted`**. Public cache: **`adb_accessible`** but incomplete.

### 9.8 Lawful acquisition

- ADB cache + downloads
- **Data package request** (Discord GDPR export) — investigator-provided JSON archive — recommended for completeness
- Token in `shared_prefs` (sandbox) — do not exfiltrate without authorization

### 9.9 Parser strategy (planned)

Primary path: normalize Discord GDPR export JSON. Secondary: parse local SQLite/Room DB if plaintext copy obtained via agent/root. Timeline: snowflake IDs → UTC timestamp.

---

## 10. WeChat

### 10.1 Package information

| Field | Value |
|-------|-------|
| **Package** | `com.tencent.mm` |
| **MFT-Pro status** | **Not implemented** |

### 10.2 Storage layout

| Category | Paths (best-known) |
|----------|-------------------|
| **Private (authoritative)** | `/data/data/com.tencent.mm/MicroMsg/{32-char-hash}/` |
| **DB** | `EnMicroMsg.db` (encrypted), `WxFileIndex.db` |
| **Media** | `…/MicroMsg/{hash}/image2/`, `video/`, `voice2/`, `attachment/` |
| **Public legacy** | `…/Pictures/WeChat/`, `…/Download/WeChat/` (device dependent) |

WeChat uses **strong encryption** (SQLCipher + per-device keys in sandbox). MicroMsg folder hash derives from device/account.

### 10.3 Artifacts

Messages, Moments (social feed), payments (Mini Programs — separate), voice, video, stickers, official accounts.

### 10.5 Access

| Artifact | Classification |
|----------|----------------|
| Sandbox `EnMicroMsg.db` | `sandbox_restricted` + encrypted |
| Decryption | `root_only` / dedicated research tooling — **not assumed in MFT-Pro** |
| Public saved media | `adb_accessible` (partial) |

### 10.7 Vendor differences

Chinese-market devices may co-install WeChat with OEM migration tools; international builds differ in backup options.

### 10.8 Lawful acquisition

- Partial media from public paths
- WeChat migration (phone-to-phone) — investigator-operated
- Cloud backup (if enabled) — out of band
- Physical extraction for encrypted DB

### 10.9 Parser strategy (planned)

Phase 1: media catalog only. Phase 2: decrypted DB research partnership / validated key extraction (legal). Do not implement bypass in core product without explicit legal review.

---

## Cross-application comparison

| App | Primary DB | Public media | Encrypted local DB | Export API |
|-----|-----------|--------------|-------------------|------------|
| WhatsApp | msgstore.db | Strong | `.crypt` backups | Chat export TXT |
| WhatsApp Business | msgstore.db | Strong | Same | Same |
| Telegram | cache4.db | Strong | Secret chats | Telegram export |
| Signal | signal.db | Moderate | Yes (modern) | Local backup |
| Messenger | threads_db2 | Moderate | Sometimes | Limited |
| Instagram | direct.db | Moderate | Sometimes | Meta export request |
| LINE | naver_line* | Moderate | Backup encrypted | LINE backup |
| Viber | viber_messages* | Moderate | Unknown | Limited |
| Discord | Room/SQLite cache | Weak | N/A | GDPR export |
| WeChat | EnMicroMsg.db | Partial | Yes | Migration only |

\*Exact filename varies by version.

---

## Future collector implementation rules

1. **Reference this document** in collector module docstring (`See docs/ANDROID_MESSAGING_STORAGE_RESEARCH.md §{App}`).
2. **Define paths in `*_config.py` only** — no inline path strings in collectors.
3. **Probe all candidate paths** — never assume single layout.
4. **Classify every skipped path** in acquisition diagnostics.
5. **Hash everything acquired**; parse only plaintext SQLite or documented exports.
6. **Version-tag** schema modules with `SUPPORTED_USER_VERSION_MAX`.

---

*Last updated: Phase 8.1.4 — Android Messaging Storage Research.*
