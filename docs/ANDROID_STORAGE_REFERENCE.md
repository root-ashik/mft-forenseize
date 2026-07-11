# Android Storage Reference

**Phase 8.1.4 — Official MFT-Pro reference for messaging artifact access classification.**

This document defines how Android stores application data, how access rules changed across OS versions, and how OEM vendors alter default layouts. All future collectors and parsers **must** classify artifacts using the vocabulary defined here before hardcoding paths.

---

## 1. Storage zones

| Zone | Typical path pattern | Owner | Default ADB access (non-root) |
|------|---------------------|-------|-------------------------------|
| **Primary shared storage** | `/storage/emulated/0/` or `/sdcard/` | User (UID) | Read/write with `adb pull` when path is world-readable or app-exported |
| **Scoped app media (public)** | `/storage/emulated/0/Android/media/{package}/` | App + MediaStore | Usually accessible; introduced Android 10, dominant Android 11+ |
| **App-specific external** | `/storage/emulated/0/Android/data/{package}/` | App | **Version dependent** — blocked for other apps/ADB on Android 11+ without `run-as` or backup APIs |
| **Legacy external app folders** | `/storage/emulated/0/{AppName}/` | App (legacy) | Often still present on upgraded devices; may be empty on fresh Android 11+ installs |
| **App-private internal** | `/data/data/{package}/` | App (UID) | **Sandbox restricted** — not readable via standard ADB on production builds |
| **App-private external (legacy)** | `/storage/emulated/0/Android/obb/{package}/` | App | Same restrictions as `Android/data` |
| **Cache (internal)** | `/data/data/{package}/cache/` | App | Sandbox restricted |
| **Cache (external)** | `…/Android/data/{package}/cache/` or media cache subdirs | App | Version dependent |
| **Download / Documents** | `/Download/`, `/Documents/` | User + apps | Accessible when app writes exports with broad visibility |
| **Backup transport** | Google Drive / OEM cloud / `.ab` files | User | Requires credentials; **not assumed decryptable** in MFT-Pro |

### MFT-Pro access classification codes

| Code | Meaning | Collector behavior |
|------|---------|-------------------|
| `adb_accessible` | Path routinely pullable via `adb pull` on unlocked developer-mode devices | Probe and acquire |
| `shared_storage` | Under emulated storage but may require MediaStore indexing | Probe; classify by probe result |
| `app_permission` | Readable only when target app grants URI or user selects files (SAF) | Document; acquire via export/intent only |
| `sandbox_restricted` | Under `/data/data/{package}/` | Never probe with shell find; mark restricted |
| `root_only` | Requires root, physical extraction, or privileged agent | Document; future Root/Agent plugins |
| `version_dependent` | Access changed at a specific API level | Record minimum/maximum API |
| `unknown` | Layout reported anecdotally; not validated on target device | Probe best-effort; flag in diagnostics |

---

## 2. Android version timeline (messaging-relevant)

### Android 10 (API 29) — Scoped storage introduced

- Apps targeting API 29+ lose broad `WRITE_EXTERNAL_STORAGE` for arbitrary paths.
- **`Android/media/{package}/`** becomes the preferred location for app-created media visible to other apps via MediaStore.
- Legacy paths (`/sdcard/WhatsApp/`, etc.) may remain on upgraded devices.
- **`/data/data/{package}/`** remains app-private; ADB cannot read without root or debuggable + `run-as`.

**Forensic impact:** Dual-path discovery required for all messaging collectors.

---

### Android 11 (API 30) — Scoped storage enforced

- **`Android/data/{package}/`** and **`Android/obb/{package}/`** are **inaccessible to other apps and ADB** on most GMS devices (except via MANAGE_EXTERNAL_STORAGE, which messaging apps rarely hold).
- Package visibility filters limit which installed packages are visible without `<queries>` manifest entries.
- **Auto-reset permissions** for unused apps (affects re-acquisition timing).

**Forensic impact:** Live databases in sandbox are definitively blocked for ADB-only labs. Public media + user exports become primary sources.

---

### Android 12 (API 31)

- **`android:exported`** requirements tighten; fewer implicit broadcast receivers.
- Approximate location; clipboard access notifications.
- **Pending intent mutability** changes affect some backup/export flows.

**Forensic impact:** Minor for storage layout; export intents may require user interaction.

---

### Android 13 (API 33)

- Granular media permissions: `READ_MEDIA_IMAGES`, `READ_MEDIA_VIDEO`, `READ_MEDIA_AUDIO` replace single storage permission for many reads.
- **`POST_NOTIFICATIONS`** runtime permission.
- **Partial photo picker** — apps may see only user-selected media, reducing completeness of MediaStore-visible artifacts.

**Forensic impact:** Media folders may be incomplete if user restricted photo access. Document permission state in acquisition summary.

---

### Android 14 (API 34)

- Selected photos access is default for many apps.
- **Foreground service types** enforced; background data collection by companion apps restricted.
- Stronger **security hardening** of `/data` keys per app.

**Forensic impact:** Connector/agent collection must run in foreground with explicit user consent.

---

### Android 15 (API 35)

- **Private Space** — secondary user profile with isolated storage; messaging apps may install twice (work + private).
- **File integrity** APIs; tighter sideloading restrictions in some regions.
- Continued refinement of partial media access.

**Forensic impact:** Check for multiple profiles / work profiles. Device inventory must list `userId` for paths.

---

### Android 16 (API 36+) — evolving

- Storage model expected to remain scoped-storage dominant.
- Treat vendor preview builds as **`unknown`** until validated on hardware.
- This document will be updated when API 36 devices are widely available in MFT-Pro test matrix.

---

## 3. Path resolution (MFT-Pro standard)

All collectors resolve storage root in this order:

1. `$EXTERNAL_STORAGE` environment variable on device
2. `/storage/emulated/0`
3. `/sdcard`
4. `/storage/self/primary`

Private sandbox paths are **never** appended to discovery queues (`is_sandbox_path()` guard in acquisition engine).

---

## 4. Vendor / OEM differences

OEM skins do not change the fundamental sandbox model but frequently add parallel storage locations and dual-app clones.

| Vendor | Notable behavior | Messaging forensic impact |
|--------|------------------|---------------------------|
| **Google Pixel** | Stock Android; timely API updates | Closest to AOSP reference paths |
| **Samsung** | Secure Folder (Knox container = separate user); Dual Messenger | Second WhatsApp/Telegram instance under different `userId`; paths under `/storage/emulated/{N}/` |
| **Xiaomi (MIUI/HyperOS)** | Dual apps; aggressive background killing; MIUI Security | Clone apps use `…/Android/data/{package}–{N}` or separate user; MIUI cleaner may purge cache |
| **OnePlus (OxygenOS/ColorOS)** | App clone feature | Duplicate package instances; verify `userId` |
| **Motorola** | Near-stock on many models | Similar to Pixel; verify unlocked bootloader policy |
| **Oppo / Realme / Vivo (ColorOS/Funtouch)** | App twin / clone | Separate storage roots per clone; private safe may hide files |
| **Huawei (EMUI, legacy)** | No GMS on newer devices; different backup stack | WhatsApp `.crypt` backups may differ; Google Drive backup absent |

### Investigation checklist (all vendors)

1. List users: `adb shell pm list users`
2. Resolve current user: `adb shell am get-current-user`
3. For each user, resolve `EXTERNAL_STORAGE` (may require `adb shell --user N`)
4. Check dual-app / clone settings in system settings
5. Record OEM backup app presence (Samsung Smart Switch, Xiaomi Mi Mover, etc.)

---

## 5. Lawful acquisition method matrix (platform-level)

| Method | Description | Typical artifacts | MFT-Pro support |
|--------|-------------|-------------------|-----------------|
| **ADB shared storage pull** | `adb pull` from emulated storage paths | Media, occasional DB copies, logs | Phase 1–8 collectors |
| **Investigator-supplied export** | User exports chat from app (TXT/ZIP) | Partial message history | Phase 8.1 chat normalizer (`exported_chat`) |
| **Local backup file** | App-generated backup on storage (e.g. WhatsApp `.crypt`) | Encrypted DB | Discovered + hashed; **not decrypted by default** |
| **Forensic Connector** | Companion app with explicit consent | Contacts, SMS, usage, public metadata | Phase 8.1.2 connector |
| **Android Backup / ADB backup** | Deprecated; app may opt out | Varies | Not relied upon |
| **Cloud backup** | Google Drive, iCloud (N/A Android) | Encrypted off-device | Out of scope unless investigator provides credentials + legal authority |
| **Root / physical** | Filesystem image of `/data` | Live DB, attachments, keys | Future Phase 8.2+ plugins |
| **Chip-off / JTAG** | Hardware extraction | Full flash | Out of scope for software-only MFT-Pro |

**Principle:** MFT-Pro never assumes encrypted backups or sandbox databases are decryptable. Document presence; parse only acquired plaintext SQLite or exports.

---

## 6. File format reference

| Format | Common locations | Parser notes |
|--------|------------------|--------------|
| **SQLite** | `*.db` in sandbox or public copies | Primary chat parser input; validate magic header `SQLite format 3` |
| **WAL** | `*.db-wal` | Pair with main DB; may contain uncheckpointed messages |
| **SHM** | `*.db-shm` | Shared memory; usually not parsed alone |
| **XML** | `shared_prefs/*.xml` | Preferences, tokens (often not message content) |
| **JSON** | Export bundles, config | Normalizer input |
| **Protobuf** | Internal caches, some Telegram structures | Future; requires schema |
| **Binary** | Stickers, encrypted backups | Hash and catalog; parse when format documented |

---

## 7. References within MFT-Pro

| Document | Purpose |
|----------|---------|
| `ANDROID_MESSAGING_STORAGE_RESEARCH.md` | Per-application deep dive |
| `MESSAGING_DATABASE_REFERENCE.md` | Database and table inventory |
| `CHAT_PARSER_STRATEGY.md` | Parser and timeline mapping |
| `APPLICATION_STORAGE_MATRIX.md` | Master artifact matrix |

**Rule:** No collector or parser should hardcode a path that is not traceable to one of these documents and the corresponding `*_config.py` entry.

*Last updated: Phase 8.1.4 — Android Messaging Storage Research.*
