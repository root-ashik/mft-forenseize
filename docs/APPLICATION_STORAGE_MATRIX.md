# Application Storage Matrix

**Phase 8.1.4 — Master artifact matrix for Android messaging applications.**

### Column definitions

| Column | Values |
|--------|--------|
| **Public** | Y = routinely on shared storage; N = sandbox only; P = partial |
| **Private** | Y = exists in `/data/data/`; N = not applicable |
| **ADB** | ✓ = standard pull; ✗ = blocked; ~ = partial; exp = export only |
| **Connector** | ✓ = Phase 8.1.2 connector may collect metadata; ✗ = not supported; ~ = partial |
| **Parser** | ✓ = MFT-Pro parser exists; ○ = planned; ✗ = encrypted/unsupported; cat = catalog only |
| **Timeline** | ✓ = emits events; ~ = partial; ✗ = none |
| **Recoverability** | High / Medium / Low / None / Encrypted |

---

## WhatsApp Messenger (`com.whatsapp`)

| Artifact | Location (representative) | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|---------------------------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages (DB) | `/data/data/…/databases/msgstore.db` | N | Y | ✗ | ✗ | ✓* | ✓ | High* |
| Messages (public copy) | `…/WhatsApp/Databases/msgstore.db` | Y | N | ~ | ✗ | ✓* | ✓ | Medium* |
| Encrypted backup | `…/Databases/msgstore.db.crypt14` | Y | N | ✓ | ✗ | ✗ | ✗ | Encrypted |
| Contacts DB | `wa.db` | P | Y | ✗/ ~ | ✗ | ✓ | ~ | Medium |
| Images | `…/Media/WhatsApp Images/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Video | `…/Media/WhatsApp Video/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Voice notes | `…/Media/WhatsApp Voice Notes/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Documents | `…/Media/WhatsApp Documents/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Stickers | `…/Media/Stickers/` | Y | N | ✓ | ✗ | cat | ✗ | High |
| Profile photos | `…/Media/WhatsApp Profile Photos/` | Y | N | ✓ | ✗ | cat | ✗ | High |
| Status / Stories | `…/Media/.Statuses/` | Y | N | ✓ | ✗ | cat | ~ | Medium |
| Calls | `msgstore.db` → `call_log` | N | Y | ✗ | ✗ | ✓ | ✓ | Medium |
| Groups | `msgstore.db` → `chat`, `group_participants` | N | Y | ✗ | ✗ | ✓ | ✓ | High* |
| Preferences | `/data/data/…/shared_prefs/` | N | Y | ✗ | ~ | ✗ | ✗ | Low |
| Logs | `…/Media/Logs/` | Y | N | ✓ | ✗ | cat | ✗ | Low |
| Chat export TXT | User `Download/` | Y | N | ✓ | ✗ | ○ | ✓ | Medium |
| Notifications | System | Y | N | ~ | ~ | ✗ | ~ | Low |

\*Requires plaintext acquired DB copy.

---

## WhatsApp Business (`com.whatsapp.w4b`)

Same matrix as WhatsApp with paths using `WhatsApp Business` folder and `com.whatsapp.w4b`. MFT-Pro parser: ○ (config inactive).

---

## Telegram (`org.telegram.messenger`)

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `cache4.db` (sandbox) | N | Y | ✗ | ✗ | ✓* | ✓ | High* |
| Secret chats | Sandbox encrypted store | N | Y | ✗ | ✗ | ✗ | ✗ | Encrypted |
| Dialogs / users | `cache4.db` | N | Y | ✗ | ✗ | ✓ | ~ | High* |
| Images | `…/Telegram/Telegram Images/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Video | `…/Telegram/Telegram Video/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Voice | `…/Telegram/Telegram Voice Messages/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Documents | `…/Telegram/Telegram Documents/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Stickers | `…/Telegram/Telegram Stickers/` | Y | N | ✓ | ✗ | cat | ✗ | High |
| Cache | `…/Telegram/Cache/` | Y | Y | ~ | ✗ | cat | ✗ | Low |
| Export bundle | `Download/Telegram/` | Y | N | ✓ | ✗ | ○ | ✓ | High |
| Calls | DB table (version dep.) | N | Y | ✗ | ✗ | ~ | ~ | Medium |
| Groups/channels | `dialogs` table | N | Y | ✗ | ✗ | ✓ | ✓ | High* |
| Preferences | `shared_prefs/` | N | Y | ✗ | ~ | ✗ | ✗ | Low |

---

## Signal (`org.thoughtcrime.securesms`)

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `signal.db` | N | Y | ✗ | ✗ | ✓* | ✓ | Medium* |
| Encrypted DB | `signal.db` (SQLCipher) | N | Y | ✗ | ✗ | ✗ | ✗ | Encrypted |
| Attachments | `/files/attachments/` | N | Y | ✗ | ✗ | cat | ~ | Medium* |
| Images (public) | `…/Signal/Signal Images/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Video | `…/Signal/Signal Video/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Voice | `…/Signal/Signal Voice Notes/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Avatars | `Signal Avatars/` | Y | Y | ✓ | ✗ | cat | ✗ | Medium |
| Local backup | `Download/Signal/` | Y | N | ✓ | ✗ | ✗ | ✗ | Encrypted |
| Groups | DB tables | N | Y | ✗ | ✗ | ✓ | ✓ | Medium* |
| Calls | DB `calls` | N | Y | ✗ | ✗ | ~ | ✓ | Low |
| Disappearing msgs | Ephemeral DB rows | N | Y | ✗ | ✗ | ✗ | ✗ | None |

---

## Facebook Messenger (`com.facebook.orca`)

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `threads_db2` | N | Y | ✗ | ✗ | ✓* | ✓ | Medium* |
| Alt DBs | `messenger.db`, `inbox.db` | N | Y | ✗ | ✗ | ✓* | ✓ | Medium* |
| Images | `…/Messenger/Messenger Images/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Video | `…/Messenger/Messenger Video/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Audio / voice | `…/Messenger/…` | Y | N | ✓ | ✗ | cat | ~ | High |
| Attachments | `Messenger Attachments/` | Y | Y | ✓ | ✗ | cat | ~ | High |
| Stickers | Media folders | Y | N | ✓ | ✗ | cat | ✗ | Medium |
| Avatars | `Messenger Avatars/` | Y | Y | ✓ | ✗ | cat | ✗ | Medium |
| Groups | DB participants | N | Y | ✗ | ✗ | ✓ | ✓ | Medium* |
| Calls | DB `calls` | N | Y | ✗ | ✗ | ~ | ✓ | Low |
| Reactions | DB table | N | Y | ✗ | ✗ | ✓ | ~ | Medium* |

---

## Instagram Direct (`com.instagram.android`)

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Direct messages | `direct.db` | N | Y | ✗ | ✗ | ✓* | ✓ | Medium* |
| Shared posts/reels | DB metadata | N | Y | ✗ | ✗ | ✓ | ✓ | Medium* |
| Images | `…/Instagram/Instagram Images/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Direct media | `…/Instagram/Direct/` | Y | N | ✓ | ✗ | cat | ~ | High |
| Stories (shared) | DB + CDN refs | N | Y | ✗ | ✗ | ~ | ~ | Low |
| Avatars | `Instagram Avatars/` | Y | Y | ✓ | ✗ | cat | ✗ | Medium |
| Groups | Thread participants | N | Y | ✗ | ✗ | ✓ | ✓ | Medium* |
| Reactions | DB | N | Y | ✗ | ✗ | ✓ | ~ | Medium* |

---

## LINE (`jp.naver.line.android`) — research

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `naver_line` DB | N | Y | ✗ | ✗ | ○ | ○ | Medium* |
| Stickers | `/files/` + public | P | Y | ~ | ✗ | ○ | ✗ | Medium |
| Media | `…/LINE/` | Y | N | ✓ | ✗ | ○ | ~ | High |
| Voice calls | DB / logs | N | Y | ✗ | ~ | ○ | ○ | Low |
| Groups | DB | N | Y | ✗ | ✗ | ○ | ○ | Medium* |
| LINE VOOM | Separate feed DB | N | Y | ✗ | ✗ | ○ | ○ | Low |
| Backup | Cloud / Keep | N | N | exp | ✗ | ✗ | ✗ | Encrypted |
| Preferences | `shared_prefs/` | N | Y | ✗ | ~ | ✗ | ✗ | Low |

---

## Viber (`com.viber.voip`) — research

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `viber_messages` DB | N | Y | ✗ | ✗ | ○ | ○ | Medium* |
| Images | `…/Viber Images/` | Y | N | ✓ | ✗ | ○ | ~ | High |
| Video | `…/Viber Videos/` | Y | N | ✓ | ✗ | ○ | ~ | High |
| Documents | `…/Viber Documents/` | Y | N | ✓ | ✗ | ○ | ~ | High |
| Calls | DB | N | Y | ✗ | ~ | ○ | ○ | Low |
| Communities | DB | N | Y | ✗ | ✗ | ○ | ○ | Medium* |
| Stickers | Cache / media | P | Y | ~ | ✗ | ○ | ✗ | Medium |

---

## Discord (`com.discord`) — research

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages (local) | Room DB / cache | N | Y | ✗ | ✗ | ○ | ○ | Low |
| Messages (export) | GDPR JSON | Y | N | exp | ✗ | ○ | ○ | High |
| Attachments | `/cache/` + `Download/` | P | Y | ~ | ✗ | ○ | ~ | Medium |
| Guild metadata | JSON cache | N | Y | ✗ | ✗ | ○ | ~ | Medium |
| Voice calls | No local history | — | — | ✗ | ✗ | ✗ | ✗ | None |
| Avatars | CDN cache | P | Y | ~ | ✗ | cat | ✗ | Low |
| Notifications | System | Y | N | ~ | ~ | ✗ | ~ | Low |

---

## WeChat (`com.tencent.mm`) — research

| Artifact | Location | Public | Private | ADB | Connector | Parser | Timeline | Recoverability |
|----------|----------|--------|---------|-----|-----------|--------|----------|----------------|
| Messages | `EnMicroMsg.db` | N | Y | ✗ | ✗ | ✗ | ✗ | Encrypted |
| Moments | `SnsMicroMsg.db` | N | Y | ✗ | ✗ | ✗ | ✗ | Encrypted |
| Images | `MicroMsg/{hash}/image2/` | N | Y | ✗ | ✗ | ○ | ~ | Medium* |
| Voice | `voice2/` | N | Y | ✗ | ✗ | ○ | ~ | Medium* |
| Video | `video/` | N | Y | ✗ | ✗ | ○ | ~ | Medium* |
| Public saved | `Pictures/WeChat/` | Y | N | ✓ | ✗ | ○ | ~ | Medium |
| Mini programs | Separate storage | N | Y | ✗ | ✗ | ✗ | ✗ | Low |
| Payments | Isolated | N | Y | ✗ | ✗ | ✗ | ✗ | Encrypted |
| Migration backup | Device-to-device | — | — | exp | ✗ | ✗ | ✗ | Unknown |

---

## Android version modifier matrix

Applies to **all apps** — multiply with artifact recoverability.

| Android | Public media ADB | `Android/data/` | Sandbox DB | Notes |
|---------|------------------|-----------------|------------|-------|
| 10 (API 29) | ✓ | ~ | ✗ | Dual path era |
| 11 (API 30) | ✓ | ✗ | ✗ | Scoped enforcement |
| 12 (API 31) | ✓ | ✗ | ✗ | — |
| 13 (API 33) | ~ | ✗ | ✗ | Partial media access |
| 14 (API 34) | ~ | ✗ | ✗ | Selected photos default |
| 15 (API 35) | ~ | ✗ | ✗ | Private Space profiles |
| 16 (API 36+) | Unknown | Unknown | ✗ | Validate on release hardware |

---

## MFT-Pro implementation status summary

| Application | Config | Collector | Parser | Phase 8.2 priority |
|-------------|--------|-----------|--------|-------------------|
| WhatsApp | ✓ | ✓ | ✓ | Maintain |
| WhatsApp Business | ✓ (inactive) | ○ | ○ | P0 |
| Telegram | ✓ | ✓ | ✓ | Export normalizer |
| Signal | ✓ | ✓ | ✓ | Maintain |
| Messenger | ✓ | ✓ | ✓ | Maintain |
| Instagram | ✓ | ✓ | ✓ | Maintain |
| LINE | ✗ | ✗ | ✗ | P1 |
| Viber | ✗ | ✗ | ✗ | P2 |
| Discord | ✗ | ✗ | ✗ | P1 (export first) |
| WeChat | ✗ | ✗ | ✗ | P3 (research gate) |

---

## Cross-reference index

| Need | Document |
|------|----------|
| Per-app narrative | `ANDROID_MESSAGING_STORAGE_RESEARCH.md` |
| DB tables | `MESSAGING_DATABASE_REFERENCE.md` |
| Parser design | `CHAT_PARSER_STRATEGY.md` |
| OS / vendor rules | `ANDROID_STORAGE_REFERENCE.md` |
| Code paths | `core/messaging/*_config.py` |

**Governance:** Any new path in code must appear as a row in this matrix before merge.

---

*Last updated: Phase 8.1.4 — Application Storage Matrix.*
