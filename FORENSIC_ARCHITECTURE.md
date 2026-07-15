# MFT-Pro Forensic Architecture

**Status:** Living document. Update this file whenever a change alters module
responsibilities, the acquisition workflow, the database schema, or a
forensic guarantee described below.

MFT-Pro is a mobile forensic acquisition and evidence-review suite for
Android devices (PySide6 desktop application), architected to grow into a
commercial-grade digital forensic platform (in the spirit of Cellebrite /
Magnet AXIOM / Oxygen Forensic Detective / Autopsy) without ever
compromising the integrity or defensibility of acquired evidence.

---

## 1. Overall Architecture

MFT-Pro is organized into four layers. Each layer only talks to the layer
directly below it; the UI never touches ADB or SQLite directly, and
collectors never touch Qt.

```mermaid
flowchart TD
    subgraph UI["UI Layer (ui/) — PySide6"]
        Dashboard[DashboardWindow]
        Viewer[EvidenceViewer]
        TViewer[TimelineViewer]
        CaseUI[CaseWizard / CaseDialog]
        Reports[ReportsView]
    end

    subgraph Controller["Controller Layer (core/extraction_manager.py)"]
        EM[ExtractionManager]
    end

    subgraph Engine["Acquisition Engine (core/acquisition/)"]
        AE[AcquisitionEngine]
        Profiles[profiles.py]
        Discovery[discovery.py]
        State[state.py]
        Telemetry[telemetry.py]
        Collectors[BaseCollector subclasses]
    end

    subgraph Support["Support Services (core/)"]
        Hashing[hashing/engine.py — HashEngine]
        Classifier[evidence/classifier.py — EvidenceClassifier]
        EvidenceDB[evidence/manager.py — EvidenceManager]
        Exceptions[utils/exceptions.py]
        Logger[utils/logger.py]
        ADBConfig[utils/adb_config.py]
    end

    subgraph Timeline["Timeline Engine (core/timeline/) — Phase 4.1/4.2"]
        TE[TimelineEngine]
        TB[TimelineBuilder]
        TS[TimelineSource subclasses]
    end

    subgraph Messaging["Messaging Framework (core/messaging/) — Phase 5.1"]
        ME[MessagingEngine]
        MP[MessagingParser subclasses]
        CB[ConversationBuilder]
    end

    subgraph Device["Device Access"]
        ADBManager[core/adb_manager.py]
        ADB[(adb / Android device)]
    end

    subgraph Persistence["Persistence"]
        DB[(SQLite — database/mft_evidence.db)]
        FS[(Filesystem — cases/&lt;case&gt;/devices/&lt;device&gt;/)]
    end

    Dashboard --> EM
    Dashboard --> TViewer
    Viewer --> DB
    Viewer --> FS
    TViewer --> TE
    TViewer -->|Open Evidence| Viewer
    CaseUI --> DB
    Reports --> DB

    EM --> AE
    AE --> Profiles
    AE --> Discovery
    AE --> State
    AE --> Telemetry
    AE --> Collectors
    Collectors --> Hashing
    Collectors --> Classifier
    AE --> EvidenceDB
    AE --> ADBManager
    AE -->|build_timeline, post-acquisition| TE
    Discovery --> ADBManager
    ADBManager --> ADB
    ADBManager --> ADBConfig

    TE --> TB
    TB --> TS
    TS -->|reads| DB
    TE -->|writes timeline_events| DB
    TE -->|search/count/iter_events| DB
    ME --> CB
    MP -->|parse → models| ME
    ME -->|store| DB
    ME -->|publish message_sent| DB

    EvidenceDB --> DB
    AE --> FS
    Collectors --> FS
    EM --> DB
```

### Layers

| Layer | Location | Responsibility |
|---|---|---|
| **UI** | `ui/` | PySide6 windows/widgets. Presents case data, evidence, and acquisition progress. Never calls ADB or SQLite directly — always goes through a manager/controller. |
| **Controller** | `core/extraction_manager.py` | Stable public API used by the UI and tests. Owns case/device identity, log buffer, and the `progress_callback`/`log_callback` contracts the dashboard depends on. |
| **Engine** | `core/acquisition/` | `AcquisitionEngine` orchestrates profile resolution, storage discovery, per-stage execution, resume, telemetry, and finalization (manifest, DB registration, integrity verification, chain of custody). Collectors under this package each own exactly one artifact type. |
| **Support services** | `core/hashing/`, `core/evidence/`, `core/utils/` | Cross-cutting, UI-agnostic services: chunked hashing, evidence classification, structured exceptions, logging, ADB path resolution. |
| **Timeline Engine** | `core/timeline/` | `TimelineEngine`/`TimelineBuilder` (Phase 4.1) incrementally derive normalized forensic events from already-acquired evidence/acquisition/device rows and persist them to `timeline_events`. Independent of the UI. Since Phase 4.2, `AcquisitionEngine.run()` calls `TimelineEngine.build_timeline()` automatically after every successful acquisition, and `ui/timeline_viewer.py` is a read-only consumer of it — the Timeline Engine itself still never imports Qt. |
| **Messaging Framework** | `core/messaging/` | `MessagingEngine` (Phase 5.1) provides a generic parser contract (`MessagingParser.discover`/`validate`/`parse`), app registry, find-or-create storage (`ConversationBuilder`), attachment linking (`AttachmentManager`), repository-backed search (`MessagingSearch`), and timeline publishing into the existing `timeline_events` table. No application-specific parsers or UI yet — WhatsApp/Telegram/Signal/etc. are added in Phase 5.2+ by registering new parser subclasses only. |
| **System Artifact Framework** | `core/system/` | `SystemEngine` (Phase 7.3.1) mirrors the Messaging/Browser Framework shape for OS-level metadata: a generic `SystemParser` contract, dependency-ordered persistence via `SystemArtifactBuilder` (one repository per artifact type), repository-backed search/analytics/correlation, and `*_detected`/`*_changed`/`*_removed` timeline publishing. `AndroidSystemParser` (Phase 7.3.2/7.3.3) is the first concrete parser: installed applications + permissions, device identity, storage volumes, Wi-Fi, Bluetooth, SIM, accounts, downloads, recent documents, and media -- all from lawfully-available, non-root `dumpsys`/`getprop`/`df` dumps plus already-acquired evidence. |
| **Investigation Engine** | `core/investigation/` | `InvestigationEngine` (Phase 7.4) is a read-only orchestration layer on top of Messaging, Browser, System, Timeline, and Evidence -- federated search (`UnifiedSearch`), case-wide analytics (`CaseAnalytics`), cross-framework correlation (`CorrelationEngine`), evidence reverse-lookup/duplicate detection (`EvidenceRelationshipEngine`), and timeline burst clustering (`TimelineCorrelation`). No new SQL, no new repositories, no acquisition/parser/timeline writes. |
| **Forensic Trail Engine** | `core/trail/` | `AndroidForensicTrailEngine` (Phase 7.5) reconstructs user activity into logical forensic trails by clustering existing timeline events, enriching them via cross-framework correlation, scoring confidence, and persisting to `forensic_trails`/`trail_steps`/`trail_artifact_links`. Never duplicates timeline events -- only groups and correlates. |
| **Device access** | `core/adb_manager.py` | The only place `subprocess`/`adb` is invoked directly. Converts raw failures into structured exceptions. |
| **Persistence** | `database/`, `cases/<case_number>/` | SQLite for case/device/evidence/custody records; the filesystem is the evidence store of record (original files + JSON artifacts). |

---

## 2. Module Responsibilities

```
MFT-Pro/
├── main.py                        Application entry point (welcome → case wizard/open → dashboard)
├── ui/                             PySide6 presentation layer
│   ├── dashboard.py                Main window: device status, acquisition trigger, navigation
│   ├── evidence_viewer.py          Case-aware evidence browser (category tree, filters, preview)
│   ├── timeline_viewer.py          Timeline Viewer (Phase 4.2) — repository-driven event browser + Open Evidence link
│   ├── case_wizard.py / case_dialog.py   Case creation / metadata editing
│   ├── device_panel.py             Live device status widget (connectivity, battery, storage)
│   ├── reports_view.py             Report generation UI (placeholder pipeline, see §8)
│   ├── settings.py                 Application settings UI (ADB path, etc.)
│   └── welcome_screen.py           Landing screen (new case / open existing case)
│
├── core/
│   ├── extraction_manager.py       ExtractionManager — the stable controller (see §3)
│   ├── adb_manager.py              ADBManager — all subprocess/adb execution + structured errors
│   ├── evidence_manager.py         Backward-compat shim → core.evidence.manager
│   ├── hashing_manager.py          Backward-compat shim → core.hashing.engine
│   │
│   ├── acquisition/                Acquisition engine and per-artifact collectors
│   │   ├── engine.py               AcquisitionEngine — orchestration (see §3)
│   │   ├── base.py                 CollectorContext + BaseCollector shared helpers
│   │   ├── profiles.py             Stage catalog + quick/standard/full_logical/custom resolution
│   │   ├── discovery.py            Storage-root discovery + pre-acquisition file discovery pass
│   │   ├── state.py                AcquisitionState — stage/file-level resume persistence
│   │   ├── telemetry.py            ProgressTelemetry + TelemetryTracker (speed/ETA, throttled)
│   │   ├── device_collector.py     Device identity/status → registers the device record
│   │   ├── app_collector.py        Installed package list (`pm list packages`)
│   │   ├── contacts_collector.py   Contacts content-provider query
│   │   ├── media_collector.py      DCIM / Pictures / Movies
│   │   ├── downloads_collector.py  Download folder
│   │   ├── document_collector.py   Office/PDF/text documents (extension-filtered full-storage scan)
│   │   ├── music_collector.py      Music folder
│   │   ├── whatsapp_collector.py   WhatsApp shared-media folder
│   │   ├── system_artifacts_collector.py  Raw dumpsys/getprop/df text dumps for the System Artifact Framework
│   │   └── inventory_collector.py  Local file-system inventory CSV of everything acquired
│   │
│   ├── evidence/
│   │   ├── classifier.py           EvidenceClassifier — single source of truth for categorization
│   │   └── manager.py              EvidenceManager — evidence table CRUD + registration
│   │
│   ├── hashing/
│   │   └── engine.py                HashEngine — chunked SHA-256/MD5, manifest writer, verification
│   │
│   ├── recovery/                   Reserved for deleted-file recovery (not yet implemented)
│   ├── reporting/                  Reserved for report generation (not yet implemented)
│   ├── timeline/                   Timeline Engine (Phase 4.1) — see below
│   │   ├── models.py                TimelineEvent — the event data model (dedup_key, severity, metadata_json)
│   │   ├── sources.py               TimelineSource + TimelineBuildContext + evidence/acquisition/device sources
│   │   ├── builder.py               TimelineBuilder — runs sources, persists events, advances watermarks
│   │   └── engine.py                TimelineEngine — public facade: build_timeline() / search() / bookmark_event()
│   │
│   ├── messaging/                  Messaging Framework (Phase 5.1) — see §4.3
│   │   ├── models.py                Conversation/Participant/Message/Attachment dataclasses
│   │   ├── parser_base.py           MessagingParser ABC + ParserContext/ParsedMessagingData
│   │   ├── app_registry.py          MessagingAppRegistry — in-memory parser registry
│   │   ├── conversation_builder.py  ConversationBuilder — find-or-create storage for parsed data
│   │   ├── attachment_manager.py    AttachmentManager — link attachments to evidence rows
│   │   ├── search.py                MessagingSearch — repository-backed search facade
│   │   └── engine.py                MessagingEngine — register/execute/store/publish facade
│   │
│   ├── system/                     System Artifact Framework (Phase 7.3.1) -- see §4.11
│   │   ├── models.py                Framework-native artifact dataclasses (Applications, Wi-Fi, Bluetooth, SIM, ...)
│   │   ├── parser_base.py           SystemParser ABC + ParserContext/ParserSource/ParsedSystemData
│   │   ├── registry.py              SystemRegistry -- in-memory parser registry, keyed by source_key
│   │   ├── artifact_builder.py      SystemArtifactBuilder -- per-type repository dispatch + detected/changed/removed diffing
│   │   ├── engine.py                SystemEngine -- register/execute/store/publish facade
│   │   ├── bootstrap.py             create_system_engine() -- registers AndroidSystemParser
│   │   ├── search.py                SystemSearch -- unified cross-artifact-type search facade
│   │   ├── analytics.py             SystemAnalytics -- per-artifact-type summaries + overall_summary() (Phase 7.3.2/7.3.3)
│   │   ├── correlation.py           SystemCorrelationEngine -- cross-framework correlation (Phase 7.3.3)
│   │   └── parsers/
│   │       ├── android_system_parser.py  AndroidSystemParser -- the first concrete SystemParser
│   │       └── readers.py                Pure dumpsys/getprop/df text-parsing helpers
│   │
│   ├── investigation/              Unified Investigation Engine (Phase 7.4) -- see §4.12
│   │   ├── models.py                UnifiedSearchResult, CaseOverview, EventCluster, DuplicateFileGroup, ...
│   │   ├── search.py                UnifiedSearch -- federated cross-framework search facade
│   │   ├── analytics.py             CaseAnalytics -- case_overview() + overall_summary()
│   │   ├── correlation.py           CorrelationEngine -- System/Browser correlation + messaging_contacts_to_accounts
│   │   ├── evidence_relationships.py EvidenceRelationshipEngine -- related_artifacts() + duplicate_files()
│   │   ├── timeline_correlation.py  TimelineCorrelation -- find_event_clusters() + events_near()
│   │   ├── engine.py                InvestigationEngine -- read-only composition facade
│   │   └── bootstrap.py             create_investigation_engine()
│   │
│   ├── trail/                      Android Forensic Trail Engine (Phase 7.5) -- see §4.13
│   │   ├── models.py                ForensicTrail, TrailStep, TrailSearchResult, ...
│   │   ├── builder.py               TrailBuilder -- cluster timeline events into activity trails
│   │   ├── correlation.py           TrailCorrelationEngine -- cross-framework trail enrichment
│   │   ├── search.py                TrailSearch -- repository-backed trail search
│   │   ├── analytics.py             TrailAnalytics -- trail_summary(), activity_frequency(), ...
│   │   ├── engine.py                AndroidForensicTrailEngine -- build/search/analyze facade
│   │   └── bootstrap.py             create_trail_engine()
│   │
│   └── utils/
│       ├── adb_config.py           ADB executable resolution (env var → settings file → common paths → PATH)
│       ├── exceptions.py           Structured exception hierarchy (see §7)
│       └── logger.py               Centralized logging (console + rotating file under logs/)
│
├── database/
│   ├── mft_database.py             MFTDatabase — schema + additive migrations
│   ├── case_manager.py             CaseManager — case/device/custody-event CRUD
│   └── repositories/               Phase 3.1: the only layer allowed to run raw SQL against evidence
│       ├── evidence_repository.py          EvidenceRepository — insert/update/find/search/filter/aggregate
│       ├── bookmark_repository.py          BookmarkRepository — evidence.bookmark_flag
│       ├── note_repository.py              NoteRepository — evidence_notes (one-to-many notes)
│       ├── acquisition_repository.py       AcquisitionRepository — acquisitions table
│       ├── migration_repository.py         EvidenceMigrationRepository — one-time evidence_index.json backfill
│       ├── timeline_repository.py          TimelineRepository — timeline_events CRUD/search/filter/pagination
│       ├── timeline_source_repository.py   TimelineSourceRepository — timeline_sources incremental watermarks
│       ├── timeline_bookmark_repository.py TimelineBookmarkRepository — timeline_bookmarks
│       ├── messaging_app_repository.py     MessagingAppRepository — messaging_apps lookup
│       ├── conversation_repository.py      ConversationRepository + ConversationMemberRepository
│       ├── participant_repository.py       ParticipantRepository
│       ├── message_repository.py           MessageRepository
│       ├── attachment_repository.py        AttachmentRepository
│       ├── message_reaction_repository.py  MessageReactionRepository
│       ├── message_call_repository.py      MessageCallRepository
│       ├── message_location_repository.py  MessageLocationRepository
│       ├── system_source_repository.py     SystemRepository -- system_sources
│       ├── installed_application_repository.py  InstalledApplicationRepository -- installed_applications
│       ├── permission_repository.py        PermissionRepository -- application_permissions
│       ├── device_repository.py            DeviceRepository -- device_information
│       ├── storage_repository.py           StorageRepository -- storage_information
│       ├── wifi_repository.py / bluetooth_repository.py / account_repository.py / sim_repository.py -- wifi_networks / bluetooth_devices / accounts / sim_information
│       ├── download_repository.py / media_repository.py -- downloads_metadata; recent_documents/media_metadata
│       ├── system_event_repository.py      SystemEventRepository -- system_events audit trail
│       ├── system_search_repository.py     SystemSearchRepository -- cross-artifact-type search
│       └── system_correlation_repository.py SystemCorrelationRepository -- cross-framework correlation queries
│       └── trail_repository.py             TrailRepository -- forensic_trails / trail_steps / trail_artifact_links
│
├── cases/                          Per-case evidence store (see §4 for layout)
├── logs/mft-pro.log                Application-wide rotating log (core.utils.logger)
├── assets/styles/theme.qss         Global dark theme (do not modify without explicit request)
└── tests/                          unittest suite (see §6)
```

**Legacy/reserved directories:** top-level `extractors/`, `parsers/`, and
`reports/` predate the Phase 1 refactor and are now empty
(only `__pycache__` remains) — all acquisition and reporting logic lives
under `core/` today. They are kept only so old `sys.path` assumptions don't
break; new code must never be added there. Top-level `hashes/`/`exports/`
are unused scratch folders from the same era.

---

## 3. Acquisition Workflow

`ExtractionManager.run_acquisition(profile, custom_stages, resume)` is the
single entry point (`run_full_acquisition()` is a thin wrapper that calls it
with `profile="full_logical"`, preserving the exact historical behavior the
dashboard and tests depend on). Everything below is handled by
`AcquisitionEngine.run()`:

```mermaid
sequenceDiagram
    participant UI as DashboardWindow
    participant EM as ExtractionManager
    participant AE as AcquisitionEngine
    participant Disc as discovery.py
    participant Col as Collector(s)
    participant ADB as ADBManager
    participant DB as EvidenceManager / SQLite

    UI->>EM: run_acquisition(profile, resume)
    EM->>EM: add_custody_event("Acquisition Started")
    EM->>AE: run(stage_executor, profile, resume)
    AE->>AE: resolve_stages(profile) via profiles.py
    AE->>AE: load AcquisitionState (if resume)
    AE->>DB: record_run() / reuse "running" acquisitions row (resume)
    AE->>ADB: discover_storage_root()
    AE->>Disc: run_discovery_pass(stages) → discovery_summary.json
    loop each resolved stage
        AE->>AE: skip if resume and stage already "success"
        AE->>EM: stage_executor(stage_name)
        EM->>Col: extract_<stage>() → collector.collect()
        Col->>ADB: run_adb(shell/pull commands)
        Col->>Col: classify_artifact() + hash once (sha256+md5)
        Col->>DB: register_evidence() — insert/update the evidence row immediately
        Col-->>AE: append evidence_index entry + telemetry
        AE->>AE: state.mark_stage(name, success/error) → save
        AE->>DB: update_status() — running counters
    end
    AE->>AE: generate_hash_manifest() from evidence_index (no re-hash, no second scan)
    AE->>AE: _verify_integrity() (re-hash + compare) → per-row integrity_status update
    AE->>DB: write chain_of_custody.json (from custody_events)
    AE->>DB: update_status() — completed/completed_with_errors + final counts
    AE-->>EM: results, manifest, discovery, verification, custody, acquisition_run
    EM->>EM: add_custody_event("Acquisition Completed")
    EM-->>UI: status/case_path/device_root/results/summary/manifest/logs
```

Every artifact follows **Acquire → Hash → Register → Commit → Continue**:
registration is no longer a batch pass over `evidence_index` at the end of
the run — `BaseCollector._append_evidence_index_entry()` calls
`CollectorContext.register_evidence()` (wired to
`AcquisitionEngine._register_evidence_entry` →
`EvidenceManager.register_file()`) the moment a file is hashed, so an
acquisition interrupted mid-run has already persisted every file it got to
before the interruption. `EvidenceManager.register_file()` upserts by
`(case_number, device_uid, destination path)`, so calling it repeatedly
for the same file — including on resume, where the previous run's
`evidence_index.json` entries are merged back in without going through
`register_evidence()` again — can never create a duplicate row.

### 3.1 Profiles

Defined in `core/acquisition/profiles.py`. A profile is an ordered subset
of the 9-stage catalog; percentages are fixed per stage so `full_logical`
reproduces the original pipeline's progress reporting exactly.

| Profile | Stages |
|---|---|
| `quick` | device_information, installed_apps, contacts, system_artifacts, file_system_inventory |
| `standard` | quick + media_files, downloads, documents |
| `full_logical` (default) | all 15 stages: device_information, installed_apps, contacts, media_files, downloads, documents, music, whatsapp_media, telegram_media, signal_media, messenger_media, instagram_media, browser_artifacts, system_artifacts, file_system_inventory |
| `custom` | caller-supplied stage list, validated against the catalog, normalized to pipeline order |

`system_artifacts` (Phase 7.3.2/7.3.3) fits every profile, including `quick`,
because every command `SystemArtifactsCollector` runs (`dumpsys`/`getprop`/`df`)
is a small text dump, not a bulk file pull — matching `quick`'s "identity +
low-risk metadata, no bulk file transfer" definition exactly.

### 3.2 Storage discovery

`discovery.discover_storage_root()` resolves the device's real external
storage root (`$EXTERNAL_STORAGE`, then probed candidates:
`/storage/emulated/0`, `/sdcard`, `/storage/self/primary`) instead of
assuming a single hardcoded path. Every collector asks
`self.ctx.storage_root` for its remote paths.

### 3.3 Discovery pass

Before any file is pulled, `discovery.run_discovery_pass()` enumerates
every pull-based stage's remote files (`find -type f`) and estimated size
(`du -sk`), writes `discovery_summary.json`, and **caches** the file list on
`CollectorContext.discovered_files` so the pull step reuses it instead of
scanning the device twice.

### 3.4 Resume

`core/acquisition/state.py`'s `AcquisitionState` is persisted to
`acquisition_state.json` after every stage. Two resume grains (matching
what ADB actually supports — pulls are not byte-resumable):

- **Stage-level:** `run(resume=True)` skips any stage already marked
  `success`.
- **File-level:** the engine reloads the previous run's
  `evidence_index.json`; `BaseCollector._pull_remote_path` skips re-pulling
  any file whose destination path is already in that index.

### 3.5 Telemetry

`core/acquisition/telemetry.py`'s `TelemetryTracker` aggregates per-file
progress (stage number, collector, files/bytes done vs. total, transfer
speed, ETA) and throttles emission. This is an **additive** channel via
`ExtractionManager.set_telemetry_callback()` — it does not replace or alter
the existing `progress_callback(percent, detail)` / `log_callback(str)`
contracts the dashboard already uses.

### 3.6 Finalization

Evidence registration happens per-file, during collection (§3 above), not
in finalization. After the stage loop, `AcquisitionEngine._finalize()`
still runs:

1. **Hash manifest** — built directly from the in-memory `evidence_index`
   (already hashed once during collection), not by re-reading every file.
   Written to `hashes/manifest.json`/`.csv` and copied to the top-level
   `hash_manifest.json`.
2. **Evidence count** — `evidence_registered` in the result/summary is a
   direct, database-backed `EvidenceRepository.count()` for this
   case/device, not a re-derived in-memory tally.
3. **Integrity verification** — every acquired file is re-hashed from disk
   and compared to its recorded digest; `{verified, mismatched, missing}`
   is recorded in `acquisition_summary.json` **and** persisted per-row on
   `evidence.integrity_status` (`verified`/`mismatched`/`missing`) via
   `EvidenceRepository.update()`.
4. **Chain of custody** — `chain_of_custody.json` is written from the
   case/device's ordered `custody_events` history.
5. **Acquisition-run finalize** — the `acquisitions` row for this run is
   updated to `completed` (or `completed_with_errors` if any stage errored
   or any individual file failed to pull) with final `files_acquired`,
   `total_size`, and verification counts; the same row is embedded as
   `acquisition_run` in the returned result and in
   `acquisition_summary.json`.
6. **Timeline build (Phase 4.2)** — once the `acquisitions` row is
   finalized, `AcquisitionEngine._build_timeline_after_acquisition()` calls
   `TimelineEngine.build_timeline(case_number, device_id)`, which
   incrementally derives any new `timeline_events` rows from the evidence
   and acquisition rows this run just committed (see §4.1). This is
   best-effort and additive: a Timeline Engine exception is logged as a
   diagnostic warning and returned as `{"new_events": 0, "error": ...}`
   rather than ever failing or masking a successful acquisition. The
   result is embedded as `timeline` in the returned result and in
   `acquisition_summary.json`.

A single file's pull failure (`BaseCollector._pull_remote_path`,
`DocumentCollector.collect`) is logged and counted
(`acquisitions`-row-level `files_failed`, surfaced in
`acquisition_summary.json`) but never aborts the rest of the folder or
marks the whole stage as failed — one bad file can never mask hundreds of
successfully acquired ones. A file skipped because a prior interrupted run
already acquired it is counted as `files_skipped` the same way.

---

## 4. Evidence Lifecycle

```mermaid
flowchart LR
    A[Device file] -->|adb pull| B[Staged local copy]
    B -->|EvidenceClassifier.classify_artifact| C[Classified copy in evidence/&lt;subcategory&gt;/]
    C -->|hash_file_dual, once| D[sha256 + md5 + size]
    D --> E[evidence_index.json entry]
    D -->|register_evidence, immediately| F[(evidence table row)]
    D --> G[hashes/manifest.json + hash_manifest.json]
    F --> H[EvidenceViewer]
    F -->|_verify_integrity, per-row| I[evidence.integrity_status]
    I --> J[acquisition_summary.json]
    G -.re-hash + compare.-> I
    K[Legacy evidence_index.json] -->|migrate_legacy_evidence_index, once| F
```

1. **Acquire** — a collector pulls a file from the device into a per-stage
   staging path, then copies it into `evidence/<subcategory>/` using
   `EvidenceClassifier.classify_artifact()` (the single shared
   categorization function — never duplicate extension lists elsewhere).
2. **Hash once** — `BaseCollector._append_evidence_index_entry()` computes
   SHA-256 and MD5 in a single chunked pass (`core.hashing.engine.hash_file_dual`,
   4 MiB chunks — never `read_bytes()` a whole file) and appends a record to
   the in-memory `evidence_index` (case, device, category, subcategory,
   local path, remote `source_path`, `collector`, both hashes, timestamps).
3. **Register immediately** — the same call site invokes
   `CollectorContext.register_evidence()` (Phase 3.2), which inserts or
   upserts the `evidence` SQLite row for that file right away — not in a
   batch pass at the end of the run. `EvidenceManager.register_file()`
   computes the full forensic field set (extension, artifact type, MIME
   type, resolved `case_id`/`device_id`, timestamps) and delegates the
   actual SQL to `EvidenceRepository` — the single source of truth for the
   UI and any future reporting/timeline/search modules. Upserting by
   `(case_number, device_uid, destination path)` means a file can never be
   registered twice, including across a resumed run.
4. **Persist the index** — `evidence_index.json` is written to the device
   root at the end of every acquisition; it is also the file-level resume
   record (independent of, and consistent with, the database rows).
5. **Manifest** — the same hashes are reused (never recomputed) to produce
   `hashes/manifest.json`/`.csv` and `hash_manifest.json`.
6. **Verify** — immediately after acquisition, every file is re-hashed from
   disk and compared to its recorded digest; the result is written both to
   `acquisition_summary.json` (run-level counts) and to each evidence row's
   `integrity_status` column (`verified`/`mismatched`/`missing`), catching
   transfer corruption or post-acquisition tampering before the examiner
   ever opens the case.
7. **Review** — Since Phase 3.3, `ui/evidence_viewer.py` is entirely
   database-driven: every category count, search, filter, sort, and page
   of results is a single `EvidenceRepository`/`AcquisitionRepository`
   query (never a filesystem scan or `evidence_index.json` read for
   metadata). The filesystem is touched only to render an actual file's
   preview (image/text/SQLite) once an evidence row is selected. Cases
   acquired before Phase 3.2 never had per-file database rows; the first
   time such a case/device is opened,
   `core.evidence.legacy_migration.migrate_legacy_evidence_index()`
   imports its `evidence_index.json` through the same
   `EvidenceManager.register_file()` path acquisition uses, then records
   the pair in `evidence_migrations` so the import — and every filesystem
   read that made it possible — never happens again for that case/device.
8. **Custody** — every lifecycle milestone (case created, device added,
   acquisition started/completed) is appended to `custody_events` and
   surfaced verbatim in `chain_of_custody.json`. Each acquisition run also
   gets its own first-class `acquisitions` row (profile, status, start/end
   time, files acquired/failed/skipped, verification counts).

### 4.1 Timeline Engine (Phase 4.1)

`core/timeline/` derives a normalized, chronological event log from data
that already exists in the database — it never scans the filesystem and
never re-derives evidence classification or hashes:

```mermaid
flowchart LR
    Evidence[(evidence table)] --> EFS[EvidenceFileEventsSource]
    Acquisitions[(acquisitions table)] --> ALS[AcquisitionLifecycleEventsSource]
    Devices[(devices table)] --> DLS[DeviceLifecycleEventsSource]
    EFS --> Builder[TimelineBuilder]
    ALS --> Builder
    DLS --> Builder
    Builder -->|bulk_insert_events, dedup_key UNIQUE| Events[(timeline_events)]
    Builder -->|advance cursor| Watermarks[(timeline_sources)]
    Watermarks -.read on next build.-> Builder
```

- **Pluggable sources.** Each `TimelineSource` (`EvidenceFileEventsSource`,
  `AcquisitionLifecycleEventsSource`, `DeviceLifecycleEventsSource`) turns
  one already-populated table into `TimelineEvent` objects: file
  created/modified/accessed and "Evidence Registered" (plus "Application
  Installed" for `category == "Applications"`) from `evidence`;
  "Acquisition Started"/"Acquisition Completed" (flagged `Warning` if the
  run `completed_with_errors`) from `acquisitions`; one-time "Device
  Connected"/"Device Information" from `devices`. Messaging and browser
  parsing are explicitly out of scope for this phase — those will be
  additional `TimelineSource` subclasses later, not a change to this
  pipeline.
- **Incremental build.** Every source is called with the watermark cursor
  `TimelineSourceRepository` saved from its previous run (the highest
  `evidence.id`/`acquisitions.acquisition_id` already processed, or the
  literal `"done"` for the one-time device source) and returns only
  events newer than that cursor plus the new cursor to persist.
  `TimelineBuilder.build(case_number, device_uid)` is safe to call after
  every acquisition (or on demand) — with no new activity since the last
  call it inserts zero rows and does no filesystem or full-table work.
- **Duplicate prevention.** Independent of the watermark, every event
  carries a source-computed `dedup_key` (e.g. `"evidence:42:file_created"`,
  `"acquisition:7:acquisition_completed"`) that is `UNIQUE` in
  `timeline_events`; `TimelineRepository.bulk_insert_events()` uses
  `INSERT OR IGNORE`, so even a rewound cursor or a re-run can never
  create a duplicate row.
- **`TimelineEngine`** is the entry point for every consumer (Timeline
  Viewer today; Reports, Messaging/Browser analysis, Recovery, AI later):
  `build_timeline(case_number, device_uid=None)` (all devices in a case if
  `device_uid` is omitted), `search()`/`count()` (date range, category,
  collector, event type, keyword, evidence/device/case ID, severity,
  bookmarked, `has_evidence` — validated `order_by` + `limit`/`offset`
  pagination, same shape as `EvidenceRepository.filter()`),
  `iter_events()` (a generator that pages through `search()` in bounded
  batches for exports/reports so a whole case's timeline is never held in
  memory at once), `get_last_built_at()` (bookkeeping read of
  `timeline_sources.last_built_at` for header display), and
  `bookmark_event()`/`list_bookmarks()` against the separate
  `timeline_bookmarks` table.

### 4.2 Timeline Integration & Timeline Viewer (Phase 4.2)

The Timeline Engine foundation (§4.1) is now wired into both the
acquisition workflow and a first read-only UI:

- **Automatic build.** `AcquisitionEngine.run()` calls
  `TimelineEngine.build_timeline(case_number, device_id)` right after the
  `acquisitions` row is finalized (§3.6, step 6) — every acquisition
  leaves the timeline immediately up to date with no separate step for
  the examiner to remember. Because the build is incremental and
  `dedup_key`-guarded (§4.1), re-running acquisition against
  already-acquired files never duplicates file-level timeline events;
  only a genuinely new `acquisitions` row produces its own
  `acquisition_started`/`acquisition_completed` pair.
- **`ui/timeline_viewer.py`** is a pure `TimelineRepository`/
  `TimelineEngine` consumer — it never builds or rebuilds the timeline
  itself, mirroring the Evidence Viewer's Phase 3.3 discipline of never
  scanning the filesystem for metadata. Its header shows case number/name,
  device, total event count, and `get_last_built_at()`; filters (search,
  date range, event type, category, collector, severity, evidence
  availability, bookmarked) are translated to `TimelineRepository`
  keyword arguments by the pure, Qt-free `build_timeline_query_kwargs()`
  helper (unit-tested without PySide6, the same pattern
  `ui.evidence_viewer.build_evidence_query_kwargs()` established); the
  table is sorted by timestamp descending by default and is
  pagination-ready (`limit`/`offset`, Previous/Next controls) rather than
  loading a whole case's events into memory.
- **Event Type/Category/Collector filter dropdowns** are populated from
  `TimelineRepository.list_distinct_event_types()/list_distinct_categories()/
  list_distinct_collectors()` — one lightweight aggregation query per
  dropdown, refreshed only on load/Refresh, never per keystroke.
- **Open Evidence.** Selecting an event with a non-null `evidence_id`
  enables an "Open Evidence" action that constructs the existing
  `EvidenceViewer` with a new `focus_evidence_id` constructor parameter.
  `EvidenceViewer` resolves that ID to its SHA-256 and applies it through
  the *same* hash-search filter every other search already uses
  (`EvidenceRepository.find_by_id()` → `hash_filter_box` → the normal
  `_apply_filter()` path) — no second, parallel evidence-lookup code path
  was introduced, and the Timeline Viewer never renders evidence content
  or metadata itself.
- **Export.** `export_events_to_csv()`/`export_events_to_json()` are pure
  functions that accept any iterable of event dicts (e.g.
  `TimelineEngine.iter_events()`) and stream rows to disk — CSV via
  `csv.DictWriter`, JSON as a manually-streamed array — so exporting a
  large, filtered result set never materializes it as one in-memory list.
  Exports always reflect the current filter state, not just the visible
  page. Read-only: no import, no PDF (deferred, see §8).
- **No timeline editing.** Bookmarking/annotation UI is deliberately not
  part of this phase — `TimelineBookmarkRepository` already exists
  (§4.1/§5) and the Viewer can *filter* by "Bookmarks", but no
  bookmark/unbookmark control is exposed yet.

### 4.3 Messaging Framework (Phase 5.1)

`core/messaging/` is application-agnostic infrastructure for every future
messaging parser (WhatsApp, Telegram, Signal, Messenger, Instagram,
Discord, LINE, WeChat, Skype, Viber, ...). There are **no**
app-specific tables (`whatsapp_messages`, etc.) — every parser writes
into the same nine generic tables (see §5).

```mermaid
flowchart LR
    Parser[MessagingParser subclass] -->|ParsedMessagingData| Engine[MessagingEngine]
    Engine --> Builder[ConversationBuilder]
    Builder --> Conv[(conversations)]
    Builder --> Part[(participants)]
    Builder --> Msg[(messages)]
    Builder --> Attach[(attachments)]
    Builder --> React[(message_reactions / calls / locations)]
    Engine -->|message_sent events| Timeline[(timeline_events)]
    Search[MessagingSearch] -->|read-only queries| Conv
    Search --> Msg
```

- **Parser contract.** Every app implements only
  `MessagingParser.discover()` / `validate()` / `parse()` against
  already-acquired evidence (`ParserContext.evidence_root`). Parsers return
  plain :mod:`core.messaging.models` objects — never SQL, never Qt.
- **Storage.** `ConversationBuilder` find-or-creates conversations
  (keyed by `case_number` + `device_uid` + `app_key` +
  `external_conversation_id`), participants (`profile_identifier`),
  messages (`external_message_id`), attachments, reactions, calls, and
  locations. Re-running a parser is safe: natural-key lookups prevent
  duplicate rows.
- **Attachments.** `AttachmentManager` resolves `evidence_id` from hash
  or path against already-registered evidence rows before inserting an
  `attachments` record and linking it on the parent message.
- **Timeline.** `MessagingEngine.publish_timeline_events()` inserts
  `message_sent` rows into the **existing** `timeline_events` table
  (source=`messaging`, category=`Messaging`) with dedup keys
  `messaging:<app_key>:<conversation_id>:<external_message_id>` — no
  separate messaging timeline.
- **Search.** `MessagingSearch` exposes repository-backed queries for
  conversation, participant, message text, application, date range,
  attachment presence, and evidence ID — no UI in this phase.
- **Registration.** `MessagingAppRegistry` + `MessagingAppRepository`
  track installed parsers; adding a new app is `engine.register_parser()`
  only — no schema or engine changes required.

### 4.4 WhatsApp Collector & Parser (Phase 5.2)

Phase 5.2 adds the **first concrete messaging parser** on top of the
Phase 5.1 framework. Collection and parsing remain strictly separated:
the collector never opens databases; the parser never talks to ADB.

```mermaid
flowchart LR
    ADB[Device via ADB] -->|pull| Collector[WhatsAppCollector]
    Collector -->|register| Evidence[(evidence)]
    Evidence -->|discover/validate/parse| Parser[WhatsAppParser]
    Parser -->|ParsedMessagingData| Engine[MessagingEngine]
    Engine --> Builder[ConversationBuilder]
    Engine -->|message_sent/received, calls, locations, ...| Timeline[(timeline_events)]
```

- **Collector** (`core/acquisition/whatsapp_collector.py`, alias
  `collectors/whatsapp_collector.py`) discovers WhatsApp artifacts per
  package (`com.whatsapp` today; `com.whatsapp.w4b` prepared in
  `core/messaging/whatsapp_config.py`). Media, databases, preferences,
  logs, and backups are attempted on a **best-effort** basis — one
  inaccessible path never aborts the whole stage. A
  `whatsapp_acquisition.json` summary is written under the device evidence
  root.
- **Parser** (`core/messaging/parsers/whatsapp_parser.py`, alias
  `parsers/whatsapp_parser.py`) subclasses `MessagingParser` and delegates
  read-only SQLite access to `whatsapp_db_reader.py` against **acquired
  copies only** (no decryption, no live `/data/data/` access). It emits
  conversations, participants, messages, attachments (linked to evidence
  IDs), replies, forwards, group membership, calls, and locations.
  Per-conversation failures produce warnings and parsing continues.
- **Validation.** `ParserValidationResult` / `core/messaging/errors.py`
  report encrypted databases, corruption, missing tables, and unsupported
  schema versions.
- **Timeline.** `MessagingEngine.publish_timeline_events()` now publishes
  `message_sent`, `message_received`, `group_created`, `participant_joined`,
  `call_started`/`call_ended`, `location_shared`, and `attachment_sent`
  events (deduped via `dedup_key`) — still only through the engine, never
  by writing to `TimelineRepository` from the parser.
- **Post-acquisition hook.** `AcquisitionEngine._parse_messaging_after_acquisition()`
  runs `create_messaging_engine()` → `execute_parser("whatsapp", ...)` after
  evidence registration, mirroring the Phase 4.2 timeline auto-build.

### 4.5 Conversation Viewer (Phase 5.3)

`ui/conversation_viewer.py` is the first read-only messaging UI. It is a
pure consumer of the Messaging Framework repositories via
:class:`core.messaging.conversation_viewer_service.ConversationViewerService`
— it never parses databases or scans the filesystem.

```mermaid
flowchart LR
    UI[ConversationViewer] --> Service[ConversationViewerService]
    Service --> ConvRepo[(conversations)]
    Service --> MsgRepo[(messages)]
    Service --> AttachRepo[(attachments)]
    Service --> TimelineRepo[(timeline_events)]
    UI -->|Open Evidence| EV[EvidenceViewer]
    UI -->|View Timeline Event| TV[TimelineViewer]
```

- **Layout.** Three-panel forensic workspace: conversation list (Private/
  Groups/Communities/Archived), chronological message table with reply/
  forward rendering, and a details panel (participants, attachments, calls,
  locations, timeline links).
- **Search & filters.** Application, conversation text, message text,
  participant, date range, message type, attachment/reply/forwarded flags —
  all mapped to repository `filter()` kwargs via pure helper functions.
- **Navigation.** Attachments open the existing `EvidenceViewer` via
  `focus_evidence_id`. Messages open the existing `TimelineViewer` via
  `focus_dedup_key` (`messaging:<app_key>:<conversation_id>:<external_id>`).
- **Export.** Read-only JSON/CSV export of the selected conversation payload.
- **Performance.** Paginated message loading with “Load Older Messages” for
  long threads; conversation summaries use a single SQL join for last-activity
  preview.

### 4.6 WhatsApp Advanced Artifact Support (Phase 5.4)

Phase 5.4 extends :class:`~core.messaging.parsers.whatsapp_parser.WhatsAppParser`
and :mod:`core.messaging.parsers.whatsapp_db_reader` to extract richer forensic
metadata from already-acquired ``msgstore.db`` copies — still no decryption,
no device access, and no schema redesign.

- **Chat list metadata** stored on ``conversations.metadata_json`` (archived,
  pinned, muted, unread count, last activity/preview/sender).
- **Group metadata** (description, creator, invite link) and **community**
  readiness (``conversation_type=channel`` when ``is_community`` is present).
- **Participants** enriched with push/display names, JID, admin status, join/
  leave times via ``participants`` + ``conversation_members``.
- **Messages** carry edited/starred/forwarded/view-once/ephemeral flags,
  delivery/read timestamps, poll payloads, contact cards, and ``unknown``
  type for unsupported ``media_wa_type`` values.
- **Attachments** metadata includes caption, mime, dimensions, duration,
  thumbnail, voice-note/GIF/sticker hints — still linked to evidence IDs only.
- **Reactions** parsed into ``message_reactions`` when ``message_reactions``
  table exists; **polls** from ``message_poll``/``message_poll_option``.
- **Calls** classified as missed/answered with voice/video distinction;
  additional timeline events published via ``MessagingEngine`` supplements.

### 4.7 Telegram Collector & Parser (Phase 6.1)

Phase 6.1 validates that the Messaging Framework is application-independent by
adding Telegram support with the same collector → evidence → parser → engine
flow as WhatsApp.

- **Packages.** Primary ``org.telegram.messenger``; ``org.thunderdog.challegram``
  (Telegram X) configured but inactive in :mod:`core.messaging.telegram_config`.
- **Collector.** :class:`~core.acquisition.telegram_collector.TelegramCollector`
  discovers media, cache, databases, logs, exports, and preferences on a
  best-effort basis; writes ``telegram_acquisition.json``; never parses.
- **Parser.** :class:`~core.messaging.parsers.telegram_parser.TelegramParser`
  subclasses :class:`~core.messaging.parser_base.MessagingParser`; SQL is confined
  to :mod:`core.messaging.parsers.telegram_db_reader`.
- **Artifacts.** Private chats, groups, supergroups, channels, participants,
  messages (replies, forwards, pins, edits), media attachments, calls,
  locations, reactions, polls, bots (metadata), usernames, read state.
- **Timeline.** Supplement events published through ``MessagingEngine`` only
  (``message_edited``, ``participant_joined/left``, ``channel_created``,
  ``group_created``, ``attachment_sent``, ``location_shared``, ``poll_created``,
  ``reaction_added``, ``call_started/ended``).
- **Resilience.** Dynamic schema detection; unknown message types become
  ``message_type=unknown``; one corrupted conversation/message does not stop
  parsing.

### 4.8 Unified Messaging Search & Analytics (Phase 6.2)

Phase 6.2 adds a cross-application investigation layer so investigators do
not need to know which app produced a message.

- **Search.** :class:`~core.messaging.search_engine.UnifiedMessagingSearchEngine`
  with :class:`~database.repositories.messaging_search_repository.MessagingSearchRepository`
  — keyword, participant, date, attachment, timeline, and boolean artifact
  filters across WhatsApp and Telegram in one query.
- **Results.** Each hit includes application, conversation, sender, preview,
  evidence/timeline availability, and navigation hints for existing viewers.
- **Analytics.** :class:`~core.messaging.analytics.MessagingAnalytics` —
  top contacts, activity, media/attachment/call stats, app usage, and a
  participant ↔ conversation communication graph (engine only, no graph UI).
- **Export.** Streaming CSV/JSON for search results and analytics summaries.
- **Performance.** Indexed repository SQL, pagination, batched streaming —
  no full-table loads.

### 4.9 Signal Collector & Parser (Phase 6.3)

Phase 6.3 adds Signal as a third concrete ``MessagingParser`` using the same
collector → evidence → parser → engine flow as WhatsApp and Telegram.

- **Package.** Primary ``org.thoughtcrime.securesms``; ``org.signal.app`` configured
  but inactive in :mod:`core.messaging.signal_config`.
- **Collector.** :class:`~core.acquisition.signal_collector.SignalCollector` acquires
  databases, media, attachments, avatars, settings, cache, logs, and backups;
  writes ``signal_acquisition.json``; never parses.
- **Parser.** :class:`~core.messaging.parsers.signal_parser.SignalParser` with SQL
  confined to :mod:`core.messaging.parsers.signal_db_reader`.
- **Integration.** Parsed Signal data appears automatically in Unified Search,
  Messaging Analytics, Communication Graph, Conversation Viewer, and Timeline
  Viewer via existing ``app_key=signal`` rows — no app-specific UI.
- **Limits.** No Signal database decryption, no deleted-message recovery, no
  Android security bypass.

### 4.10 Facebook Messenger & Instagram Direct (Phase 6.4)

Phase 6.4 adds Meta messaging platforms using the same collector → evidence →
parser → engine architecture validated by WhatsApp, Telegram, and Signal.

- **Messenger.** ``com.facebook.orca`` (``com.facebook.lite`` inactive) via
  :class:`~core.acquisition.messenger_collector.MessengerCollector` and
  :class:`~core.messaging.parsers.messenger_parser.MessengerParser`.
- **Instagram Direct.** ``com.instagram.android`` (``com.instagram.lite`` inactive)
  via :class:`~core.acquisition.instagram_collector.InstagramCollector` and
  :class:`~core.messaging.parsers.instagram_parser.InstagramParser`.
- **Timeline supplements** include ``shared_post``, ``shared_reel``, and
  ``shared_story`` for Instagram shared-content metadata.
- **Unified Search / Analytics** pick up ``app_key=messenger`` and
  ``app_key=instagram`` automatically — no app-specific UI.

### 4.11 System Artifact Framework (Phase 7.3.1) & Android System Parser (Phase 7.3.2/7.3.3)

`core/system/` is a fourth generic, application-independent parser
framework -- the same shape as Messaging (§4.3) and Browser, but for
OS-level metadata instead of conversations or browsing history.

```mermaid
flowchart LR
    ADB[Device via ADB] -->|dumpsys/getprop/df| Collector[SystemArtifactsCollector]
    Downloads[(Downloads/Documents/Media evidence)] --> Parser
    Collector -->|register| Evidence[(evidence: system_metadata)]
    Evidence -->|discover/validate/parse| Parser[AndroidSystemParser]
    Parser -->|ParsedSystemData| Engine[SystemEngine]
    Engine --> Builder[SystemArtifactBuilder]
    Builder --> Apps[(installed_applications / application_permissions)]
    Builder --> DevInfo[(device_information)]
    Builder --> Storage[(storage_information)]
    Builder --> Net[(wifi_networks / bluetooth_devices)]
    Builder --> Ident[(accounts / sim_information)]
    Builder --> Files[(downloads_metadata / recent_documents / media_metadata)]
    Engine -->|*_detected/*_changed/*_removed events| Timeline[(timeline_events)]
    Engine --> Events[(system_events audit trail)]
```

- **Framework (Phase 7.3.1).** `SystemParser.discover()`/`validate()`/`parse()`
  return only `core.system.models` dataclasses (`InstalledApplication`,
  `DeviceInfo`, `StorageVolume`, `WifiNetwork`, `BluetoothDevice`,
  `AccountInfo`, `SimInfo`, `DownloadArtifact`, `RecentDocument`,
  `MediaArtifact`) -- never SQL, never Qt. `SystemArtifactBuilder` is the
  only place that decides whether an artifact is newly seen, changed, or
  gone (`upsert_with_diff` against the artifact's own repository), because
  a database-free parser cannot know that on its own; it emits the
  corresponding `*_detected`/`*_changed`/`*_modified`/`*_connected`/
  `*_paired`/`*_added`/`*_removed` `SystemTimelineEvent`, which
  `SystemEngine.publish_timeline_events()` records into both
  `system_events` (an artifact-framework-local audit trail) and the
  shared `timeline_events` table (`source="system"`), deduping supplements
  that share a `dedup_key` before persisting either one.
- **Android parser (Phase 7.3.2/7.3.3).** `AndroidSystemParser` is the
  first concrete `SystemParser`. Every artifact it parses is
  lawfully available without root: `dumpsys package packages` (installed
  applications + requested/granted permissions), `df` (storage volumes),
  `getprop` (device identity **and** `gsm.*` SIM/carrier properties --
  never ICCID or credentials), `dumpsys wifi`, `dumpsys bluetooth_manager`,
  `dumpsys account` (account type/name only, never auth tokens); Downloads/
  Recent Documents/Media are read directly from the evidence folders the
  existing `DownloadsCollector`/`DocumentCollector`/`MediaCollector`
  already populated, never re-acquired. Every artifact from every raw
  dump shares one `SystemSource` identity
  (`android-system-<device_uid>`), so a single "Android Device" source
  accumulates everything regardless of which dump produced it.
- **Collector.** `core/acquisition/system_artifacts_collector.py`
  (`system_artifacts` stage) pulls the raw `dumpsys`/`getprop`/`df` text
  dumps into `evidence/system_metadata/*.txt`, registering each as an
  evidence row like any other collector; one failing command (varies by
  OEM/Android version) never prevents the rest from being attempted.
  `system_artifacts` fits every profile, including `quick` (§3.1), because
  none of its commands are a bulk file pull.
- **Post-acquisition hook.** `AcquisitionEngine._parse_system_after_acquisition()`
  runs `create_system_engine()` (registers `AndroidSystemParser`) and
  executes every registered parser after evidence registration --
  mirroring the Phase 4.2 timeline auto-build and the Phase 5.2/7.1
  messaging/browser post-acquisition hooks exactly. Best-effort and
  additive: a System Framework failure is logged as a diagnostic warning
  and never masks an otherwise-successful acquisition.
- **Phase 7.3.3 -- richer field extraction.** `core/system/parsers/readers.py`
  was extended (parsing only, still zero SQL) so every Phase 7.3.3
  artifact type carries the detail the raw dumps actually contain rather
  than just its identity:
  - **Wi-Fi** -- `_parse_current_wifi_connection()` reads `dumpsys wifi`'s
    live `mWifiInfo`/`LinkProperties` block once per dump (IP address,
    gateway, DNS servers, device MAC, DHCP/static `IP assignment`) and
    attaches it only to whichever configured/scan-result network matches
    the live SSID, which that network's `is_connected=True`.
  - **Bluetooth** -- `bluetooth_manufacturer_from_mac()` maps a paired
    device's MAC OUI prefix to a manufacturer via a small, explicitly
    non-exhaustive vendor table (never a guess for an unknown OUI);
    ACL state (`CONNECTED`/`DISCONNECTED`) and `deviceClass` are parsed
    alongside `bondState`.
  - **Accounts** -- `classify_account_provider()` maps an account's
    Android authenticator `type` to one of the ten providers the spec
    requires (Google/Samsung/Xiaomi/Microsoft/Facebook/Telegram/WhatsApp/
    Signal/Instagram/Messenger) via ordered substring matching (most
    specific first, e.g. Telegram's `org.telegram.messenger` before the
    generic `messenger` pattern) -- unrecognized types keep their raw
    `account_type` with `provider=None` rather than being mis-classified.
    Still never reads a password or auth token; `dumpsys account` cannot
    expose either.
  - **SIM** -- `parse_sim_properties()` now supports multiple SIM slots
    (`getprop`'s comma-separated `gsm.sim.state`/`gsm.operator.alpha`/...
    values, one component per physical slot) and additionally surfaces
    ICCID, IMSI (only ever read from an already-lawfully-obtainable
    `getprop` value, never derived or brute-forced), roaming state, and
    active state per slot.
  - **Downloads** -- `download_completion_state()` classifies a file as
    `"interrupted"` if its name still carries a browser/download-manager
    in-progress suffix (`.crdownload`, `.part`, `.download`, ...) or
    `"completed"` otherwise -- the only lawfully-observable, non-root
    signal of completion; `guess_mime_type()` wraps stdlib `mimetypes`.
  - **Media** -- `image_gps_coordinates()` converts EXIF GPS rationals to
    signed decimal degrees via Pillow (returns `None` for any image
    without a `GPSInfo` IFD -- the normal case); `audio_video_technical_metadata()`
    uses `mutagen` for duration/codec/bitrate on audio and MP4-family
    video containers (empty dict for anything it cannot open, e.g.
    AVI/MKV -- never guessed).
  Every one of these is best-effort: a field simply is `None`/omitted
  when the raw dump doesn't contain it, never fabricated.
- **Phase 7.3.3 -- state-based timeline events.** `SystemArtifactBuilder`
  is the only place that can detect a *transition* (connected -> not,
  present -> gone), because that requires comparing against what a
  previous acquisition already stored -- a database-free parser cannot
  know this on its own. It reads back each row's `metadata_json` (via a
  new `_previous_metadata()` helper) before every upsert to decide which
  event(s) apply:
  - **Wi-Fi** -- `wifi_saved` the first time a configured network is
    seen (or changes), `wifi_connected`/`wifi_disconnected` on an
    `is_connected` transition (compared against the previous run's
    stored `is_connected` in `metadata_json`).
  - **Bluetooth** -- `bluetooth_paired` for a new/changed bonded device,
    `bluetooth_connected`/`bluetooth_disconnected` on an `is_connected`
    transition, same pattern as Wi-Fi.
  - **Accounts** -- `account_added`/`account_updated` (the latter when
    `sync_enabled`/`account_name` changes, via `upsert_with_diff`'s
    `watch_fields`) and `account_removed` (`_detect_removed_accounts()` --
    an account present in a prior acquisition but absent from the
    current dump).
  - **SIM** -- `sim_inserted` on first sight or change,
    `sim_removed` (`_detect_removed_sims()`, mirrors the accounts removal
    detector) when a previously-seen slot vanishes from a subsequent
    `getprop` dump.
  - **Downloads** -- `download_detected` the first time a file is seen
    (or its metadata changes), and `download_completed`/
    `download_interrupted` on a `completion_state` transition read from
    `metadata_json` (e.g. a `.crdownload` file later renamed to its final
    name flips `interrupted -> completed`).
  - **Recent Documents** -- `document_recent` every time a file is seen
    (there is no non-root, lawfully-observable "was this just opened"
    signal beyond the file simply existing in the Recent Documents
    evidence folder; `document_opened` is reserved for the day a richer,
    root-derived MRU source is added).
  - **Media** -- `media_created`/`media_modified`, following the same
    detected/changed shape every other artifact type already used.
  Every event's `dedup_key` is derived from the artifact's stable
  identity plus the event type, so re-running an unchanged acquisition
  (however many times) never inserts a duplicate `system_events` or
  `timeline_events` row -- see the duplicate-prevention tests in
  `tests/test_system_phase733_pipeline.py` and
  `tests/test_system_phase733_duplicate_and_performance.py`.
- **Analytics & search.** `SystemAnalytics.application_summary()`/
  `device_summary()`/`storage_summary()` (Phase 7.3.2) plus, as of Phase
  7.3.3, `wifi_summary()`, `bluetooth_summary()`, `account_summary()`,
  `sim_summary()`, `download_summary()`, `recent_document_summary()`, and
  `media_summary()` are all real, repository-backed aggregations -- no
  hardcoded values anywhere. `overall_summary()` (aliased as `summary()`
  for backward compatibility) combines every section into one dict.
  `SystemSearch` is a repository-backed cross-artifact-type search facade
  (mirrors `UnifiedBrowserSearchEngine`) that already covered every Phase
  7.3.3 artifact type from Phase 7.3.1's `SystemSearchRepository`.
  `SystemCorrelationEngine` joins system artifacts against other
  frameworks' tables, entirely read-only:
  - `downloads_to_browser_downloads()` / `downloads_to_messaging_attachments()`
    -- a download file matched by filename against browser download
    history and messaging attachments respectively.
  - `media_to_messaging_attachments()` / `media_to_browser_downloads()` /
    `media_to_gallery_evidence()` -- gallery media matched to messaging
    attachments, browser-downloaded files, or its own `evidence` row.
  - `accounts_to_installed_applications()` / `accounts_to_messaging_applications()`
    -- an account's classified provider matched against installed
    packages and registered messaging apps sharing that namespace.
  - `wifi_to_browser_timeline()` -- Wi-Fi connection events correlated
    with same-day browser activity.
  - `sim_to_device_profile()` -- SIM carrier/operator paired with the
    device profile.
  `summary()` returns every correlation in one dict; all nine methods
  return plain lists of dicts (no framework-specific ORM/UI objects), so
  a future viewer can render them without any correlation-layer changes.
- **No UI yet.** Search/analytics/correlation are engine-only; a System
  Artifacts viewer is future work (see §8).

### 4.12 Unified Investigation Engine (Phase 7.4)

`core/investigation/` is a **read-only orchestration layer** that sits
above the existing Messaging, Browser, System, Timeline, and Evidence
frameworks. It never writes SQL, never adds repository files, never
parses acquired data, and never publishes timeline events -- every method
delegates to an existing per-framework engine/repository and performs any
joining/grouping/clustering in plain Python over the rows those delegates
already return.

```mermaid
flowchart TB
    subgraph existing [Existing frameworks - untouched]
        MsgEngine[MessagingEngine<br/>search / analytics]
        BrowserEngine[BrowserEngine<br/>unified_search / analytics / correlation]
        SystemEngine[SystemEngine<br/>search / analytics / correlation]
        TimelineEngine[TimelineEngine<br/>search across all sources]
        EvidenceRepo[EvidenceRepository<br/>filter / find_by_id]
    end

    subgraph investigation ["core/investigation/ (new, read-only)"]
        UnifiedSearch[UnifiedSearch]
        CaseAnalytics[CaseAnalytics]
        CorrelationEngine[CorrelationEngine]
        EvidenceRel[EvidenceRelationshipEngine]
        TimelineCorr[TimelineCorrelation]
        InvestigationEngine[InvestigationEngine facade]
    end

    MsgEngine --> UnifiedSearch
    BrowserEngine --> UnifiedSearch
    SystemEngine --> UnifiedSearch
    EvidenceRepo --> UnifiedSearch
    TimelineEngine --> UnifiedSearch

    MsgEngine --> CaseAnalytics
    BrowserEngine --> CaseAnalytics
    SystemEngine --> CaseAnalytics
    EvidenceRepo --> CaseAnalytics

    SystemEngine --> CorrelationEngine
    BrowserEngine --> CorrelationEngine

    EvidenceRepo --> EvidenceRel
    MsgEngine --> EvidenceRel
    BrowserEngine --> EvidenceRel
    SystemEngine --> EvidenceRel
    TimelineEngine --> EvidenceRel

    TimelineEngine --> TimelineCorr

    UnifiedSearch --> InvestigationEngine
    CaseAnalytics --> InvestigationEngine
    CorrelationEngine --> InvestigationEngine
    EvidenceRel --> InvestigationEngine
    TimelineCorr --> InvestigationEngine
```

- **`InvestigationEngine`** (`core/investigation/engine.py`) -- pure
  composition facade, mirrors `SystemEngine`'s `.search`/`.analytics`/`.correlation`
  sub-facade pattern one level up. Created via
  `create_investigation_engine(db_path)` (`bootstrap.py`).
- **`UnifiedSearch`** -- federated search across five domains
  (`messaging`/`browser`/`system`/`evidence`/`timeline`). Each domain is
  queried independently (up to `limit + offset` rows), hits are normalized
  into `UnifiedSearchResult`, merged, sorted by `event_time` descending,
  then sliced. Best-effort federated merge, not a single distributed index
  (see §8 technical-debt note).
- **`CaseAnalytics`** -- `case_overview()` (device count, evidence count,
  per-framework artifact totals, timeline span) plus `overall_summary()`
  bundling every framework's own `summary()`/`overall_summary()` payload.
  `summary()` is an alias, matching `SystemAnalytics`'s convention.
- **`CorrelationEngine`** -- `summary()` combines
  `SystemCorrelationEngine.summary()` and
  `BrowserCorrelationEngine.summary()` plus the one genuinely new
  cross-domain signal:
  `messaging_contacts_to_accounts()` matches a system account's actual
  identifier (`accounts.account_name` phone/email) against messaging
  participants for the same provider (complements
  `SystemCorrelationEngine.accounts_to_messaging_applications`, which only
  matches provider namespace).
- **`EvidenceRelationshipEngine`** -- `related_artifacts(evidence_id)`
  reverse-lookups one evidence item across Messaging/Browser/System/Timeline
  (each framework already supports `evidence_id` filtering); `duplicate_files()`
  groups evidence rows by non-empty `sha256` in Python.
- **`TimelineCorrelation`** -- `find_event_clusters()` groups consecutive
  timeline events within a sliding `window_minutes` and returns only bursts
  spanning at least `min_domains` distinct `source` values (e.g. a
  `system` Wi-Fi connect + `browser` download within five minutes);
  `events_near()` finds every event within a window of a reference
  timestamp. Explicitly best-effort heuristic -- no statistical scoring.
- **No UI yet.** Investigation Engine is engine-only; a unified case
  dashboard/viewer is future work (see §8).

### 4.13 Android Forensic Trail Engine (Phase 7.5)

`core/trail/` reconstructs isolated artifacts and timeline events into
**logical forensic trails** -- ordered activity sequences an investigator
can follow (e.g. browser search → visit → download → file created → APK
installed → app opened → WhatsApp message), without ever duplicating
timeline events or redesigning any existing framework.

```mermaid
flowchart TB
    Evidence[(Evidence Database)] --> Timeline[(Timeline Engine)]
    Timeline --> Messaging[(Messaging Framework)]
    Messaging --> Browser[(Browser Framework)]
    Browser --> System[(System Framework)]
    System --> Investigation[(Investigation Engine)]
    Investigation --> TrailEngine[AndroidForensicTrailEngine]
    TrailEngine --> Builder[TrailBuilder]
    Builder --> Correlation[TrailCorrelationEngine]
    Builder --> Repo[(forensic_trails / trail_steps / trail_artifact_links)]
    TrailEngine --> Search[TrailSearch]
    TrailEngine --> Analytics[TrailAnalytics]
```

- **Pipeline.** `TrailBuilder.build_trails()` reads timeline events via
  the existing `TimelineEngine` (never writes to `timeline_events`),
  clusters consecutive events within a configurable `window_minutes`
  (default 5), maps each event to a trail step (message, search, visit,
  download, install, wifi_connected, ...), classifies the trail into one
  of nine types (`communication`, `browser`, `file`, `application`,
  `network`, `media`, `device`, `download`, `installation`), enriches
  via `TrailCorrelationEngine` (delegates to Investigation/System/Browser
  correlation for cross-framework links), computes a `confidence_score`,
  and persists to three additive tables via `TrailRepository`.
- **Confidence scoring.** Every trail receives a 0.0–1.0 score based on:
  number of supporting steps/artifacts, cross-framework domain agreement,
  timestamp consistency, and penalties for duplicate evidence hashes or
  missing referenced evidence rows -- never fabricated.
- **Trail types & step sequences.** Each trail type defines an expected
  step vocabulary (Communication: message → reply → reaction → attachment
  → location → call → forward; Browser: search → visit → redirect →
  download → open → share; File: created → modified → copied → moved →
  shared; etc.). Steps are populated from real timeline events; future
  placeholders (`delete`) are defined but only emitted when a lawful
  signal exists.
- **Correlation.** `TrailCorrelationEngine` automatically links browser
  downloads ↔ evidence files, evidence ↔ messaging attachments, evidence
  ↔ media metadata, timeline ↔ browser/messaging/system activity, APK ↔
  installed applications, and browser search ↔ downloaded files -- all
  via existing repository/engine methods, stored in `trail_artifact_links`.
- **Search & analytics.** `TrailSearch` supports filtering by file,
  application, participant, browser URL, SSID, Bluetooth device, date
  range, timeline window, and minimum confidence -- all repository-backed
  via `TrailRepository.search()`. `TrailAnalytics` exposes
  `trail_summary()`, `activity_frequency()`, `application_usage()`,
  plus per-type activity methods (`communication_activity()`,
  `download_activity()`, `browser_activity()`, `system_activity()`,
  `device_activity()`).
- **Investigator output.** Each trail provides: Trail ID, start/end
  time, primary application, related applications, evidence IDs, timeline
  IDs, supporting artifacts, confidence score, and evidence count --
  via `ForensicTrail.to_dict()` / `AndroidForensicTrailEngine.get_trail()`.
- **No UI yet.** Trail Engine is engine-only; a Trail Viewer is future
  work (see §8).

---

## 5. Database Schema Overview

SQLite database at `database/mft_evidence.db` (`database/mft_database.py`).
Schema changes must be **additive** (nullable new columns via idempotent
`ALTER TABLE`, guarded by a `_migrate_*` method) so existing case data never
breaks.

```mermaid
erDiagram
    CASES ||--o{ DEVICES : "has"
    CASES ||--o{ CUSTODY_EVENTS : "logs"
    DEVICES ||--o{ CUSTODY_EVENTS : "logs"
    CASES ||--o{ EVIDENCE : "case_number"
    DEVICES ||--o{ EVIDENCE : "device_uid"

    CASES {
        int case_id PK
        text case_number UK
        text case_name
        text examiner_name
        text organization
        text description
        text created_at
        text updated_at
    }
    DEVICES {
        int device_id PK
        int case_id FK
        text device_uid
        text model
        text manufacturer
        text android_version
        text serial
        text status
        text created_at
    }
    CUSTODY_EVENTS {
        int event_id PK
        int case_id FK
        int device_id FK "nullable"
        text event_type
        text event_message
        text timestamp
    }
    EVIDENCE {
        int id PK
        text case_number
        text device_uid
        int case_id "Phase 3.1, nullable FK"
        int device_id "Phase 3.1, nullable FK"
        text filename
        text extension "Phase 3.1"
        text artifact_type "Phase 3.1"
        text mime_type "Phase 3.1"
        text path "destination path"
        text destination_path "Phase 3.1, mirrors path"
        text source_path "Phase 2"
        int size
        text sha256
        text md5
        text created_time
        text modified_time
        text accessed_time "Phase 3.1"
        text acquired_time
        text file_type
        text category "Phase 2"
        text collector_name "Phase 2"
        text acquisition_status "Phase 2"
        text integrity_status "Phase 3.1"
        int deleted_flag "Phase 3.1, reserved for recovery"
        int recovered_flag "Phase 3.1, reserved for recovery"
        int bookmark_flag "Phase 3.1"
    }
    EVIDENCE_NOTES {
        int note_id PK
        int evidence_id FK
        text note_text
        text author
        text created_at
    }
    ACQUISITIONS {
        int acquisition_id PK
        text case_number
        text device_uid
        int case_id "nullable FK"
        int device_id "nullable FK"
        text profile
        text status
        text started_at
        text completed_at
        int files_acquired
        int total_size
        int verified_count
        int mismatched_count
        int missing_count
    }
    EVIDENCE_MIGRATIONS {
        int id PK
        text case_number
        text device_uid
        text migrated_at
        text source_path
        int records_imported
    }
    TIMELINE_EVENTS {
        int timeline_id PK
        text case_number
        text device_uid
        int case_id "nullable FK"
        int device_id "nullable FK"
        int evidence_id "nullable FK"
        text event_timestamp_utc
        text event_timestamp_local "nullable, see note below"
        text source
        text collector_name
        text artifact_type
        text category
        text event_type
        text title
        text description
        text severity "Info / Warning / Error"
        text source_file
        text evidence_reference "sha256, an immutable pointer"
        text metadata_json
        text dedup_key UK
        text created_at
    }
    TIMELINE_SOURCES {
        int id PK
        text case_number
        text device_uid
        text source_name
        text last_cursor "opaque incremental-build watermark"
        text last_built_at
        int events_generated
    }
    TIMELINE_BOOKMARKS {
        int id PK
        int timeline_id FK UK
        text note
        text created_at
    }
    EVIDENCE ||--o{ EVIDENCE_NOTES : "has"
    EVIDENCE ||--o{ TIMELINE_EVENTS : "evidence_id"
    TIMELINE_EVENTS ||--o| TIMELINE_BOOKMARKS : "bookmarked as"
    MESSAGING_APPS ||--o{ CONVERSATIONS : "app_key"
    CONVERSATIONS ||--o{ PARTICIPANTS : "has"
    CONVERSATIONS ||--o{ MESSAGES : "contains"
    CONVERSATIONS ||--o{ CONVERSATION_MEMBERS : "roster"
    PARTICIPANTS ||--o{ CONVERSATION_MEMBERS : "member of"
    MESSAGES ||--o{ ATTACHMENTS : "has"
    MESSAGES ||--o{ MESSAGE_REACTIONS : "has"
    MESSAGES ||--o| MESSAGE_CALLS : "call log"
    MESSAGES ||--o| MESSAGE_LOCATIONS : "location"
    EVIDENCE ||--o{ ATTACHMENTS : "evidence_id"
    EVIDENCE ||--o{ MESSAGES : "evidence_id"
```

**Messaging tables (Phase 5.1):** `messaging_apps` (app registry),
`conversations`, `participants`, `conversation_members`, `messages`,
`attachments`, `message_reactions`, `message_calls`, `message_locations`.
Every table is generic — distinguished by `app_key`, never by per-app
table names. Indexes exist on the query columns the repository layer
needs (case/device/app/conversation/timestamp/participant/evidence/hash).

**System Artifact Framework tables (Phase 7.3.1, §4.11):** `system_sources`
(source registry, mirrors `messaging_apps`/`browser_apps`), plus one table
per artifact type -- `installed_applications`, `application_permissions`,
`device_information`, `storage_information`, `wifi_networks`,
`bluetooth_devices`, `accounts`, `sim_information`, `downloads_metadata`,
`recent_documents`, `media_metadata` -- and `system_events` (a
framework-local audit trail, separate from `timeline_events`). Every
artifact table shares the same `UNIQUE (case_number, device_uid,
source_key, source_id, external_*_id)` dedup key, enforced by
`BaseSystemArtifactRepository` (`database/repositories/_system_artifact_base.py`)
so every concrete repository (`InstalledApplicationRepository`, ...)
implements the upsert-with-diff pattern exactly once.

**Forensic Trail Engine tables (Phase 7.5, §4.13):** `forensic_trails`
(reconstructed activity trail header: type, time span, primary/related
applications, confidence score, evidence count),
`trail_steps` (ordered steps within a trail, linking to `timeline_events`
and `evidence` rows), and `trail_artifact_links` (cross-framework
correlation links discovered during trail enrichment). Trails are deduped
by `UNIQUE (case_number, device_uid, external_trail_id)` -- re-running
`TrailBuilder.build_trails()` updates existing trails in place rather
than creating duplicates. The Trail Engine never writes to
`timeline_events`.

Notes:

- `devices` has a `UNIQUE (case_id, device_uid)` constraint (migrated from
  an earlier, incorrect global-unique constraint) — the same physical
  device can legitimately appear in multiple cases.
- `evidence` still links to `cases`/`devices` primarily by **string**
  `case_number`/`device_uid` (historical; both are stable, human-assigned
  identifiers used everywhere else in the app). Phase 3.1 additively added
  nullable `case_id`/`device_id` integer columns, resolved and populated by
  `EvidenceManager.register_file()` at write time via `CaseManager`
  lookups, so future modules can join on IDs without breaking any existing
  string-keyed query.
- The Phase 2 and Phase 3.1 columns on `evidence` are all nullable/defaulted
  so pre-Phase-2/3 rows and call sites remain valid; every migration is an
  idempotent `ALTER TABLE ... ADD COLUMN` guarded by a `_migrate_*` method.
- `evidence_notes` is a separate one-to-many table (not a single `notes`
  text column) so multiple, individually timestamped and attributable
  investigator notes can be kept per evidence item — the more forensically
  correct shape for an audit trail.
- `acquisitions` is a first-class per-run database record (profile,
  status, counts). Since Phase 3.2, `AcquisitionEngine.run()` creates the
  row via `AcquisitionRepository.record_run()` when a run starts (or
  reuses a still-`running` row when resuming an interrupted run), updates
  it with running counters after every stage, and finalizes it to
  `completed`/`completed_with_errors` with final counts and verification
  results.
- Indexes exist on `evidence.{filename, category, sha256, md5,
  collector_name, case_number, case_id, device_uid, device_id, extension}`
  for the query patterns the repository layer and future Evidence
  Viewer/Search/Timeline modules need.
- Indexes exist on `timeline_events.{case_number, device_uid,
  event_timestamp_utc, category, collector_name, event_type, evidence_id}`
  (plus the implicit unique index on `dedup_key`) so date-range, category,
  collector, event-type, and evidence-linked lookups never require a full
  table scan even for a large, long-running investigation.
- The filesystem, not SQLite, is the evidence store of record — the
  database is a queryable index over what's on disk plus custody metadata.
- `evidence_migrations` (Phase 3.3) is a `UNIQUE (case_number, device_uid)`
  bookkeeping table with no FK relationship to anything else — it exists
  purely so `migrate_legacy_evidence_index()` can guarantee the one-time
  `evidence_index.json` backfill for a pre-Phase-3.2 case/device runs
  **at most once**, ever, regardless of how many times the Evidence Viewer
  is opened for it.
- `timeline_events` (Phase 4.1) links to `cases`/`devices`/`evidence` the
  same way `evidence` does: primarily by string `case_number`/`device_uid`
  (always populated), with nullable `case_id`/`device_id`/`evidence_id`
  integer FKs resolved at build time when the case/device is registered.
  `dedup_key` is `UNIQUE` and is the actual duplicate-prevention mechanism —
  it is set once per (natural key, event type) by the source that creates
  the event (e.g. `evidence:<id>:file_created`,
  `acquisition:<id>:acquisition_completed`,
  `device:<case>:<device>:device_connected`) and never recomputed, so
  re-running the builder is always safe. `event_timestamp_utc` currently
  stores the same local-clock timestamp string the rest of the schema uses
  (from `evidence.created_time`/`modified_time`/etc., which come from
  `os.stat()` on the examiner's machine, not a captured device timezone);
  `event_timestamp_local` exists and is nullable for when a real UTC/local
  distinction becomes available (device timezone capture would need to be
  added to the Acquisition Engine, out of scope for this phase) — see
  "Ongoing hardening" in §8.
- `timeline_sources` (Phase 4.1) is the incremental-build ledger consumed
  only by `TimelineBuilder`/`TimelineSourceRepository` — one row per
  `(case_number, device_uid, source_name)`, `UNIQUE`-constrained, storing
  an opaque `last_cursor` each `TimelineSource` subclass defines the
  meaning of. It is bookkeeping, not forensic evidence, and is never read
  by the UI.
- `timeline_bookmarks` (Phase 4.1) is a separate table (not a flag column
  on `timeline_events`) so a bookmark can carry its own investigator note,
  mirroring how `evidence_notes` is kept separate from `evidence` for the
  same reason.

### 5.1 Repository layer (Phase 3.1)

`database/repositories/` is the **only** place raw SQL against the
evidence database is allowed to live. UI code and higher-level managers
must call into a repository instead of holding a `sqlite3` connection:

- `EvidenceRepository` — `insert()`, `update()`, `find_by_id()`,
  `find_by_case_and_path()`, `search()` (substring match across
  filename/path/hashes/category), `filter()` (Phase 3.3: search text +
  category/extension/collector/status/bookmark/date-range filters + a
  validated `order_by` + `limit`/`offset` pagination, all AND-combined in
  one query), `count()` (same filter kwargs as `filter()`, for "N of M"
  totals without loading rows), `list_by_category()`, `count_by_category()`
  (the category tree's `GROUP BY` aggregation), `list_distinct_device_uids()`.
- `BookmarkRepository` — `bookmark()`, `is_bookmarked()`, `list_bookmarked()`.
- `NoteRepository` — `add_note()`, `list_notes()`, `delete_note()`.
- `AcquisitionRepository` — `record_run()`, `update_status()`,
  `find_by_id()`, `list_by_case()`, `latest_for_device()`.
- `EvidenceMigrationRepository` (Phase 3.3) — `is_migrated()`,
  `get_status()`, `mark_migrated()`; backs the one-time legacy
  `evidence_index.json` backfill described in §4.
- `TimelineRepository` (Phase 4.1; extended Phase 4.2) —
  `insert_event()`/`bulk_insert_events()` (dedup'd via `INSERT OR IGNORE`
  on `dedup_key`), `find_by_id()`, `find_by_dedup_key()`, `filter()`/
  `count()` (date range, category, collector, artifact type, event type,
  severity, keyword, evidence/case/device ID, bookmarked, `has_evidence`
  — validated `order_by` + `limit`/`offset`), and the Phase 4.2
  `list_distinct_event_types()`/`list_distinct_categories()`/
  `list_distinct_collectors()` lightweight aggregations that back the
  Timeline Viewer's filter dropdowns.
- `TimelineSourceRepository` (Phase 4.1; extended Phase 4.2) —
  `get_watermark()`, `update_watermark()` (idempotent upsert that
  accumulates `events_generated`) backing `TimelineBuilder`'s incremental
  rebuild, plus `list_for_case()` and `get_latest_build_time()` (the
  Timeline Viewer header's "Timeline Generated" bookkeeping read).
- `TimelineBookmarkRepository` (Phase 4.1) — `bookmark()`, `unbookmark()`,
  `is_bookmarked()`, `list_bookmarked()`.
- `MessagingAppRepository` (Phase 5.1) — `register()`, `find_by_key()`,
  `list_all()`.
- `ConversationRepository` (Phase 5.1) — `insert()`, `update()`,
  `find_by_id()`, `find_by_external_id()`, `filter()`, `count()`.
- `ConversationMemberRepository` (Phase 5.1) — `add_member()`,
  `find_by_id()`, `list_by_conversation()`.
- `ParticipantRepository` (Phase 5.1) — `insert()`, `update()`,
  `find_by_id()`, `find_by_profile_identifier()`, `list_by_conversation()`,
  `search()`.
- `MessageRepository` (Phase 5.1) — `insert()`, `update()`, `find_by_id()`,
  `find_by_external_id()`, `filter()`, `count()`, `list_by_conversation()`.
- `AttachmentRepository` (Phase 5.1) — `insert()`, `update()`,
  `find_by_id()`, `find_by_evidence_id()`, `list_by_message()`,
  `list_by_hash()`.
- `MessageReactionRepository` / `MessageCallRepository` /
  `MessageLocationRepository` (Phase 5.1) — `insert()`, `find_by_id()`,
  list helpers.
- `SystemRepository` (Phase 7.3.1) — `system_sources` CRUD, mirrors
  `MessagingAppRepository`.
- `InstalledApplicationRepository` / `PermissionRepository` /
  `DeviceRepository` / `StorageRepository` / `WifiRepository` /
  `BluetoothRepository` / `AccountRepository` / `SimRepository` /
  `DownloadRepository` / `DocumentRepository` / `MediaRepository`
  (Phase 7.3.1) — all subclass `BaseSystemArtifactRepository`
  (`upsert()`, `upsert_with_diff()`, `filter()`, `count()`), one per
  System Artifact Framework table (§5).
- `SystemEventRepository` (Phase 7.3.1) — `system_events` audit trail,
  `upsert()`/`filter()`.
- `SystemSearchRepository` (Phase 7.3.1) — cross-artifact-type search
  over every System Framework table, mirrors `MessagingSearchRepository`.
- `SystemCorrelationRepository` (Phase 7.3.3) — read-only joins across
  System Framework tables and Browser/Messaging/`evidence` tables
  (downloads↔browser downloads, media↔messaging attachments/evidence,
  accounts↔installed applications, SIM↔device profile).
- `TrailRepository` (Phase 7.5) — `forensic_trails`/`trail_steps`/
  `trail_artifact_links` CRUD, search, and analytics aggregations for
  the Android Forensic Trail Engine (§4.13).

`core.evidence.manager.EvidenceManager` (the Phase 1/2 API that
`AcquisitionEngine` and the rest of the app already depend on) is now a
thin layer on top of `EvidenceRepository`: it computes forensic metadata
(hashes, stat times, MIME type, artifact kind, resolved case/device IDs)
and delegates all persistence to the repository, so there is exactly one
implementation of the evidence-table SQL in the whole codebase. Its public
signature is unchanged, so `AcquisitionEngine`, the UI, and every existing
test kept working without modification.

`core.evidence.legacy_migration.migrate_legacy_evidence_index()` (Phase
3.3) is the one-time bridge for cases acquired before per-file database
registration existed: given a `(case_number, device_uid, device_root)`,
it checks `EvidenceMigrationRepository.is_migrated()` first, does nothing
if the database already has evidence for that scope, and otherwise
imports `evidence_index.json` through `EvidenceManager.register_file()`
(re-hashing in chunks via `hash_file_dual` for legacy entries that never
recorded an MD5) before marking the pair migrated. It is called from
`ui/evidence_viewer.py` before every other database read, and is a no-op
on every call after the first for a given case/device.

### On-disk case layout

```
cases/<case_number>/
├── case.json
└── devices/<device_id>/
    ├── metadata.json                 Device identity snapshot
    ├── evidence_index.json           Full evidence-index (source of resume + registration)
    ├── acquisition_summary.json      Per-run summary (profile, discovery, integrity, counts)
    ├── discovery_summary.json        Pre-acquisition discovery pass results
    ├── acquisition_state.json        Stage-level resume checkpoint
    ├── hash_manifest.json            Top-level copy of the hash manifest
    ├── hashes/manifest.json|.csv     Canonical hash manifest
    ├── custody/chain_of_custody.json Ordered custody event history
    ├── logs/acquisition.log          Tab-delimited action/status log
    ├── evidence/<category>/...       Classified acquired files
    ├── inventory/, timeline/, reports/, exports/   Reserved for future modules
```

---

## 6. Coding Standards

- **Type hints everywhere.** All new/modified functions carry parameter and
  return type hints; prefer precise container types (`List[Dict[str, Any]]`)
  over bare `dict`/`list`.
- **Docstrings explain intent, not mechanics.** Module and class docstrings
  should say *why* a design choice was made (especially backward-compat
  constraints) — not restate the code line-by-line. Avoid comments that
  just narrate obvious code.
- **PEP 8 + `from __future__ import annotations`** in every module.
- **Logging, never `print()`.** Use `core.utils.logger.get_logger(__name__)`
  for anything below the acquisition log-callback layer; `ExtractionManager`
  and collectors use the injected `log`/`diagnostic`/`write_log` callables so
  every message reaches the console, `logs/mft-pro.log`, and
  `acquisition.log` consistently.
- **Structured exceptions, no silent failures.** Raise from the hierarchy in
  `core/utils/exceptions.py` (see §7); never swallow an exception with a
  bare `except: pass`. UI-facing status helpers (`ADBManager.is_device_connected`,
  `get_device_info`) are the one intentional exception — they must never
  raise because the dashboard polls them continuously, so they catch
  internally and degrade to a safe fallback value.
- **One source of truth per concern.** Evidence categorization only in
  `EvidenceClassifier`; hashing only in `core.hashing.engine`; ADB path
  resolution only in `core.utils.adb_config`. Never re-duplicate an
  extension list, hashing loop, or path-probing table elsewhere.
- **Collectors are single-purpose.** Each collector under `core/acquisition/`
  owns exactly one artifact type, extends `BaseCollector`, and returns
  `{"status": "success"|"error", "path": ..., ...}` — collectors never raise
  out of `collect()` except via a deliberate `AcquisitionError`/`ADBError`
  the caller is expected to handle.
- **Backward compatibility is a hard constraint.** `ExtractionManager`'s
  public method names/signatures, `run_full_acquisition()`'s return shape,
  and the dashboard's `progress_callback`/`log_callback` contracts must
  never change without updating every caller and test in the same change.
  New capability is added additively (new methods/kwargs with safe
  defaults), not by breaking existing signatures.
- **Threading (Qt).** Long-running work (`acquire_device`, etc.) runs on a
  `QThread` + `QObject` worker; connect cleanup signals (`finished` →
  `deleteLater`) and never block the GUI thread on ADB calls.
- **Tests accompany behavior changes.** Every new acquisition capability
  needs a `unittest` case under `tests/` using the `FakeADBManager` pattern
  (see `tests/test_extraction_manager.py`, `tests/test_acquisition_resume.py`)
  rather than a real device. The existing regression tests
  (`test_extraction_manager.py`, `test_hashing_manager.py`) encode hard
  backward-compatibility constraints and must keep passing unmodified.
- **Tests use an isolated database.** `ExtractionManager`/`AcquisitionEngine`
  accept an optional `db_path` (Phase 3.2); every test that runs a real
  acquisition passes a temp-file path so it never reads or writes
  `database/mft_evidence.db`. Production/UI call sites omit it and get the
  shared application database, unchanged.
- **UI theme is frozen.** Do not modify `assets/styles/theme.qss` or
  introduce inline stylesheets/colors without an explicit design request.

---

## 7. Forensic Principles

MFT-Pro's credibility as a forensic tool rests on these non-negotiable
properties, all currently enforced in code:

### 7.1 Evidence integrity
- Files are pulled from the device and never modified in place afterward.
- Every acquired file is hashed with **both** SHA-256 and MD5 in a single
  chunked pass (`core.hashing.engine.hash_file_dual`) — never loaded fully
  into memory, so integrity holds even for multi-gigabyte artifacts.
- **Post-acquisition integrity verification** re-hashes every file from
  disk and compares it against the digest recorded at collection time,
  surfacing `verified`/`mismatched`/`missing` counts in
  `acquisition_summary.json` before an examiner ever relies on the data.

### 7.2 Chain of custody
- Case creation, device registration, and acquisition start/completion are
  recorded as `custody_events` rows the moment they happen — not
  reconstructed after the fact.
- `chain_of_custody.json` is generated automatically at the end of every
  acquisition directly from that event log, giving each device an
  independently auditable custody trail alongside its evidence.

### 7.3 Reproducibility
- Acquisition profiles (`quick`/`standard`/`full_logical`/`custom`) are
  declarative stage lists — the exact same profile against the same device
  state produces the same stage set and evidence categorization every time.
- `evidence_index.json`, `discovery_summary.json`, and
  `acquisition_state.json` together fully describe what was attempted,
  what was found, and what succeeded/failed — enough to explain or replay
  a run without guessing from logs alone.
- Structured, typed exceptions (`ADBNotFoundError`, `ADBTimeoutError`,
  `ADBCommandError`, `AcquisitionError`) mean failures are categorized
  consistently instead of being distinguishable only by parsing a message
  string.

### 7.4 Non-destructive acquisition
- All device interaction is read-only (`adb shell`, `adb pull`); MFT-Pro
  never issues a command that writes to, deletes from, or modifies the
  source device.
- Resume logic only ever *skips redundant re-pulls of already-acquired
  files* — it never deletes or overwrites a previously acquired evidence
  file, preserving the first-acquired copy and its original hash.

### 7.5 Transparency
- Every acquisition writes a full, timestamped `acquisition.log` in
  addition to the buffered in-memory log surfaced to the UI, so the exact
  sequence of ADB commands, successes, and failures is always recoverable
  for review or testimony.

---

## 8. Future Roadmap

Phases below build on the current foundation without altering the
guarantees in §7. Each should get its own architecture-plan document
before implementation, following the same "preserve existing behavior,
extend additively" discipline used in Phases 1–2.

| Phase | Scope |
|---|---|
| **Phase 3.4 — UI exposure of Engine 2.0** | Surface acquisition profiles, resume, and rich telemetry (stage/file/speed/ETA) in the dashboard instead of the single always-`full_logical` button; a live progress panel driven by `set_telemetry_callback`, and an `acquisitions`-table-backed run history view. |
| **Phase 3.5 — Bookmark/note editing UI** | The Evidence Viewer displays bookmarks and read-only notes (Phase 3.3); add an actual toggle-bookmark action and a note-entry form wired to `BookmarkRepository.bookmark()`/`NoteRepository.add_note()`. |
| **Phase 4.3 — Messaging & browser timeline sources** | Add `TimelineSource` subclasses that parse messaging (WhatsApp, SMS) and browser history/bookmarks databases into `timeline_events`, following the exact `generate(context) -> (events, cursor)` contract Phase 4.1 established — no changes to `TimelineBuilder`/`TimelineRepository` should be required. |
| **Phase 4.4 — Timeline bookmarking/annotation UI** | The Timeline Viewer (Phase 4.2) can already *filter* by bookmarked status and `TimelineBookmarkRepository` already exists (Phase 4.1); add the actual bookmark/unbookmark control and any free-text annotation wired to it, mirroring Phase 3.5's evidence note-editing UI. |
| **Phase 5.2 — WhatsApp parser** | First concrete `MessagingParser` subclass: discover/validate/parse WhatsApp databases from acquired evidence, register with `MessagingEngine`, auto-publish `message_sent` timeline events. No Conversation Viewer UI yet. |
| **Phase 5.3 — Additional messaging parsers** | Telegram, Signal, Messenger, and other parsers following the same `MessagingParser` contract — each is registration + parser module only, no schema changes. |
| **Phase 5.4 — Conversation Viewer UI** | Read-only UI over `MessagingSearch`/`MessageRepository` — conversation list, message thread, participant panel, attachment preview via existing Evidence Viewer linking. |
| **Phase 5.5 — Deleted file recovery** | Implement `core/recovery/` (carving/undelete for common Android storage layouts) behind the same collector/evidence-index/hash pattern used by acquisition; populate `evidence.deleted_flag`/`recovered_flag` and `messages.deleted_flag`/`recovered_flag`. |
| **Phase 6 — Reporting pipeline** | Implement `core/reporting/report_generator.py` to produce examiner-ready PDF/HTML case reports (case summary, custody trail, evidence manifest, integrity verification results, timeline excerpt, and messaging summaries) using `reportlab`. |
| **Phase 7 — iOS acquisition** | Introduce a device-backend abstraction so `AcquisitionEngine`/collectors can target `libimobiledevice`-based iOS logical acquisition alongside the existing ADB backend, without duplicating the profile/discovery/resume/telemetry machinery. |
| **Phase 7.3.4 — System Artifacts viewer UI** | `AndroidSystemParser`/`SystemAnalytics`/`SystemSearch`/`SystemCorrelationEngine` now fully cover every artifact type through Phase 7.3.3 (§4.11); build a read-only System Artifacts viewer over them, mirroring the Conversation Viewer's (§4.5) relationship to the Messaging Framework. **Phase 7.4's `InvestigationEngine` is now available as the unified backend** for a cross-framework case dashboard (federated search, case overview, evidence relationships, timeline clusters) -- a single UI can mount `InvestigationEngine` instead of wiring five separate framework facades. |
| **Phase 7.5 — Trail Viewer UI** | `AndroidForensicTrailEngine` (§4.13) now reconstructs cross-framework activity trails with confidence scoring, search, and analytics; build a read-only Trail Viewer over `TrailSearch`/`TrailAnalytics`, mirroring the Investigation Engine's relationship to the per-framework viewers. |
| **Phase 8 — Multi-examiner / case server** | Move `mft_evidence.db` behind a proper client-server database (or sync layer) for lab environments with multiple concurrent examiners, while keeping the local-first single-examiner mode as the default. |
| **Ongoing hardening** | Close the remaining known tech debt: `MFTDatabase` connection lifecycle (`ResourceWarning: unclosed database` in tests). Injectable `db_path` now also covers `EvidenceViewer`/`TimelineViewer` (Phase 3.3/4.2); `DeviceCollector`/`CaseDialog`/`TimelineBuilder`'s case/device ID resolution still read case/device records through the shared `database.case_manager` module-level connection and would need a similar injectable path to fully isolate tests. The evidence category/extension dropdowns in the Evidence Viewer are still a fixed list rather than populated from `count_by_category()`/`DISTINCT extension` (the Timeline Viewer's equivalent dropdowns *are* DB-populated as of Phase 4.2, via `list_distinct_*` — a template for eventually doing the same in the Evidence Viewer). `timeline_events.event_timestamp_utc` is not yet true UTC (see §5 note) pending device-timezone capture in the Acquisition Engine. `BaseSystemArtifactRepository.upsert()`/`upsert_with_diff()` (like the equivalent Browser/Messaging repository methods) commit once per row rather than batching a source's rows into one transaction; Phase 7.3.3's large-dataset performance tests (`tests/test_system_phase733_duplicate_and_performance.py`) measured ~44ms/row on this basis, which is fine for typical device volumes (dozens–hundreds of Wi-Fi/Bluetooth/account/SIM rows) but would benefit from a batched-commit pass across all three frameworks if acquisitions routinely produce many thousands of rows per artifact type. `document_opened` (Phase 7.3.3, §4.11) is defined end-to-end but never emitted by `AndroidSystemParser` today — no non-root, lawfully-observable Android signal distinguishes "opened" from "merely present in Recent Documents" yet. **`UnifiedSearch`'s federated pagination** (Phase 7.4, §4.12) fetches up to `limit + offset` rows per domain independently before merging in Python — correct for per-case investigation volumes, not a true distributed search index. **`TimelineCorrelation.find_event_clusters()`** and **`TrailBuilder`'s event clustering** (Phase 7.5, §4.13) use fixed window/threshold defaults with heuristic confidence scoring — deliberate best-effort reconstruction, not ground-truth activity detection. **`message_deleted`/`file_deleted` trail steps** are defined but only emitted when a lawful deletion signal exists in acquired data. |

---

### 4.14 Acquisition Engine 3.0 and Performance (Phase 7.6)

Phase 7.6 stabilizes the existing forensic platform for real-device,
multi-gigabyte acquisitions without adding new artifact types or schema
changes. The acquisition workflow is now an explicit **13-step pipeline**
with continuous progress mapped through `core/acquisition/pipeline.py`:

1. Detect device  
2. Read device information  
3. Verify ADB state  
4. Discover storage  
5. Build acquisition inventory → `discovery_inventory.json`  
6. Estimate files/size (from inventory)  
7. Execute acquisition (collectors, byte/file-weighted progress)  
8. Register evidence (batched `EvidenceRepository.upsert_many`)  
9. Verify hashes (per-file integrity with progress)  
10. Build timeline  
11. Build forensic trails (`AndroidForensicTrailEngine`)  
12. Finalize case (manifest, custody)  
13. Write `coverage_report.json`

**Discovery inventory** (`core/acquisition/discovery_inventory.py`) probes
standard Android paths before acquisition, recording `path`, `accessible`,
`estimated_files`, `estimated_bytes`, and `reason_skipped` (permission
denied, sandbox, path missing, empty folder).

**Coverage report** (`core/acquisition/coverage.py`) summarizes acquired
vs unavailable artifacts (images, messaging media/database, browser,
system artifacts) plus a `skip_log` of every skipped path with reason.

**Real progress** flows through `PipelineProgress` →
`ExtractionManager._handle_pipeline_progress` → dashboard progress bar
and `ProgressTelemetry` (files/bytes/speed/ETA/collector/current file).
Acquisition runs on a `QThread`; evidence queries and thumbnails no
longer block the UI thread.

**Evidence Viewer performance:** SQL `LIMIT`/`OFFSET` pagination (500 rows
per page), 300 ms debounced search, background `EvidenceQueryWorker`
thread for filter/count queries, lazy preview (no table-row thumbnail
loading). Target: 50,000+ evidence rows without loading all rows into
memory.

**Background processing:** Hash manifest, integrity verification,
timeline build, messaging/browser/system parse, and trail reconstruction
run inside the acquisition worker thread (not on the GUI thread). Post-
acquisition UI remains responsive via signal/slot updates only.

**Collector logging:** `CollectorContext.report_artifact_skipped` records
every skipped folder/artifact with reason; stage failures continue the
run instead of aborting.

**Validation workflow:** Optimized for Motorola Edge-class devices
(Android 16) — continuous progress, batched DB writes, no fake 0/35/100%
jumps. Real-device soak testing remains examiner-side; automated tests
cover pipeline math, discovery inventory, coverage, batch upsert,
pagination, and worker contracts in `tests/test_phase76_performance.py`.

---

### 4.15 Intelligent Acquisition Manager (Phase 7.7)

Phase 7.7 replaces the one-click dashboard acquisition flow with a
**wizard-based, capability-aware** workflow while preserving
``ExtractionManager.run_full_acquisition()`` for backward compatibility
and tests.

**Wizard pages** (`ui/acquisition_wizard.py`):

1. Case Details — case metadata review  
2. Device Detection — manufacturer, model, Android version, API level,
   encryption, storage, battery, root, USB debugging (`device_probe.py`)  
3. Investigation Type — Chat Investigation (default), Full Logical,
   Standard, Quick (`investigation_types.py`)  
4. Capability Scan — non-destructive inventory (`capability_scan.py` →
   `capability_report.json`)  
5. Application Capabilities — per-app artifact matrix (media, databases,
   WAL/SHM, preferences, logs, backups) with skip reasons  
6. Review & Estimate — file count, size, duration (`estimate.py`)  
7. Acquisition Progress — real-time telemetry on a background thread

**Capability scan** probes messaging app paths from each app's
``*_config.artifact_targets()`` without copying files. Sandboxed
``/data/data/*`` paths are flagged with reason codes.

**Acquisition queue** (`acquisition_queue.json`) is built from the
capability report and investigation type before streaming acquisition
begins.

**Post-acquisition reports:**

- `coverage_report.json` — per-application acquired vs unavailable (Phase 7.6)  
- `quality_score.json` — 0–100 Acquisition Quality Score + grade  
- Chat Readiness — parser readiness and recoverability per messaging app

**Plugin registry** (`core/acquisition/plugins/registry.py`) reserves
extension points for Restore Workspace, Export Import, Root Plugin,
Forensic Agent, and Cloud Import without changing parser or evidence
architecture.

**API additions** (additive only):

- ``ExtractionManager.scan_capabilities()``  
- ``ExtractionManager.probe_device()``  
- ``ExtractionManager.run_intelligent_acquisition()``  
- ``run_acquisition(..., investigation_type=, capability_report=)``

Tests: `tests/test_phase77_acquisition_manager.py`.

---

### 4.16 Android Validation Lab & Acquisition Intelligence (Phase 7.8)

Phase 7.8 adds a **read-only validation layer** on top of the
acquisition pipeline. It evaluates completeness using stored reports and
the Evidence Database only — **never rescans the device via ADB** and
does not change Evidence DB schema, Timeline Engine, Messaging/Browser/
System frameworks, or Investigation Engine architecture.

**Module layout** (`core/validation/`):

| Module | Role |
|--------|------|
| `validation_engine.py` | Orchestrator: `case_number` + `device_uid` → `ValidationReport` |
| `coverage_analyzer.py` | Domain coverage % from discovered vs acquired counts |
| `missing_artifacts.py` | Per-app/browser/system artifact matrix with skip reasons |
| `recoverability.py` | Chat recoverability from capability + coverage + parser output |
| `parser_readiness.py` | Ready / Partial / Unavailable with missing dependencies |
| `analytics.py` | `ValidationAnalytics` — missing-artifact stats, coverage history |
| `export.py` | `validation_report.json` and `validation_report.csv` |
| `models.py` | `ValidationReport`, `CoverageScore`, `MissingArtifact`, … |

**Validation workflow:**

1. Resolve device root: `{cases}/{case_number}/devices/{device_uid}/`
2. Load JSON artifacts (if present):
   - `capability_report.json` (Phase 7.7 scan)
   - `coverage_report.json` (Phase 7.6 post-acquisition)
   - `quality_score.json` (Phase 7.7)
   - `discovery_inventory.json`, `acquisition_summary.json`
3. Query Evidence DB (counts, categories, integrity), Timeline,
   Trails, Conversations, Messages, System analytics
4. Build `ValidationReport` — no ADB calls

**Coverage model:**

Each domain score = `acquired / discovered × 100`:

- **Messaging** — capability target availability + coverage flags
- **Browser** — browser data/media accessibility + parse results
- **System** — system artifact stages + parsed repository counts
- **Media / Documents / Downloads / Applications** — evidence index
  counts vs discovery inventory estimates
- **Overall** — weighted sum across all domains

**Recoverability model:**

Per messaging app (WhatsApp, Telegram, Signal, Messenger, Instagram):

- `database_available`, `backup_available`, `media_available` from
  capability targets and coverage flags
- `parser_ready` from conversation/message counts or quality score
- `recoverability` and `recommended_workflow` derived from those facts
  (e.g. backup without DB → "Restore Workspace")

Values are **never guessed** — only capability reports, coverage
reports, quality score, and parser output counts.

**Parser readiness:**

| Status | Meaning |
|--------|---------|
| Ready | Parsed output exists, no missing dependencies |
| Partial | Evidence present but incomplete parse or missing deps |
| Unavailable | No evidence or app not installed |

**UI** — `ui/validation_viewer.py`:

- Coverage cards (Messaging, Browser, System, Media, …)
- Missing artifacts table
- Chat recoverability matrix
- Parser readiness table
- Acquisition quality, timeline completeness, evidence counts
- Export JSON / CSV buttons
- Dashboard nav: **Validation Lab**

**Exports:**

- `validation_report.json` — full structured report
- `validation_report.csv` — flat rows for spreadsheets (coverage,
  missing artifacts, recoverability, parser readiness)

**Analytics** (`ValidationAnalytics`):

- Most commonly missing artifacts
- Average acquisition coverage (per report + history file)
- Coverage history (`.validation_history.json` under cases root)
- Application success rates (acquired / catalog artifacts)

**Future integration with Phase 8 Chat Acquisition:**

Validation Lab identifies sandboxed databases, encrypted backups, and
partial media acquisitions. Phase 8 plugins (Restore Workspace, Root
Plugin, Forensic Agent) will consume `MissingArtifact.recommended_next_step`
and `ChatRecoverability.recommended_workflow` to route investigators to
the correct recovery path without changing parser architecture.

Tests: `tests/test_phase78_validation.py`.

---

### 4.17 Real Device Validation & Acquisition Optimization (Phase 7.9)

Phase 7.9 transforms MFT-Pro from a framework validated by automated
tests into a **production-ready acquisition tool** by recording rich
diagnostics on every real-device run. No Evidence Database schema changes
and no parser architecture changes — all output is JSON + existing tables.

**Module layout** (`core/acquisition/` additions):

| Module | Role |
|--------|------|
| `diagnostics.py` | `AcquisitionDiagnosticsCollector` — per-artifact event log |
| `diagnostics_report.py` | Assemble full report from collector + DB queries |
| `diagnostics_export.py` | `acquisition_diagnostics.json` / `.csv` |
| `optimizer.py` | Slow dirs, failures, duplicates, retry analysis + suggestions |
| `chat_diagnostics.py` | Per messaging app DB/WAL/backup/media/parser status |
| `integrity_validation.py` | Hash, duplicate, orphan, timeline/parser/trail linkage |
| `performance_metrics.py` | Throughput and timing metrics |
| `weighted_progress.py` | Byte/file-weighted smooth 0–100% progress |

**Acquisition diagnostics workflow:**

1. At run start, `AcquisitionEngine` creates `AcquisitionDiagnosticsCollector`
2. `CollectorContext.report_artifact_diagnostic` records every discovery
   and pull attempt (path, bytes, elapsed time, success/failure, retries)
3. Stage timings captured for each collector and post-acquisition phase
4. At finalize, `build_acquisition_diagnostics_report()` merges:
   - Artifact log
   - Optimizer analysis + suggestions
   - Chat acquisition diagnostics
   - Evidence integrity validation
   - Performance metrics
5. Written to `{device_root}/acquisition_diagnostics.json`
6. Summary also includes `skip_log`, `stage_results`, `acquisition_diagnostics`

**Per-artifact fields:**

- discovery result, acquisition attempt, success/failure
- elapsed time, bytes transferred, failure reason, retry count

**Live progress (Phase 7.9):**

`ProgressTelemetry` and `PipelineProgress` extended with:

- current stage, application, artifact, file
- transferred files, bytes, speed, ETA, elapsed time

`WeightedProgressCalculator` uses `discovery_summary` byte/file weights
so progress advances smoothly across stages instead of jumping.

**Optimizer findings:**

- Slow directories (by elapsed time)
- Failed paths and inaccessible artifacts
- Duplicate pulls (by path and hash)
- Zero-byte transfers and repeated retries
- Investigator-facing optimization suggestions

**Chat acquisition diagnostics:**

Per app (WhatsApp, Telegram, Signal, Messenger, Instagram):

- database/WAL/SHM/backup/media found
- parser executed + result
- failure reason + recommended next action

**Evidence integrity validation:**

- Hash verification counts (from integrity pass)
- Duplicate evidence (hash and path)
- Orphan evidence (no timeline or parser linkage)
- Timeline, parser, and trail linkage counts

**Performance metrics:**

- Acquisition throughput (MB/s, files/s)
- Evidence registration speed
- Timeline and trail generation time
- Parser throughput (messages/s)

**UI** — `ui/acquisition_diagnostics_viewer.py`:

- Performance summary
- Artifact status table
- Failures and retries
- Chat acquisition matrix
- Optimization suggestions
- Integrity validation summary
- Export JSON / CSV
- Dashboard nav: **Diagnostics**

**Exports:**

- `acquisition_diagnostics.json`
- `acquisition_diagnostics.csv`

Tests: `tests/test_phase79_acquisition_diagnostics.py`.

---

### 4.18 Crash Diagnostics & Stability Framework (Phase 7.9.2)

Phase 7.9.2 hardens MFT-Pro against unexpected termination during
real-device acquisition. No new forensic features — only stability,
diagnostics, crash recovery, and debugging infrastructure.

**Module layout** (`core/debug/`):

| Module | Role |
|--------|------|
| `crash_handler.py` | Global `sys.excepthook`, `threading.excepthook`, QThread wrappers |
| `context.py` | Thread-safe runtime snapshot (stage, collector, ADB command, progress) |
| `watchdog.py` | Acquisition stage START/END/duration tracking |
| `heartbeat.py` | Worker heartbeat every 2s; stale detection |
| `memory_monitor.py` | RAM/CPU/resource sampling every 5s |
| `safe_process.py` | `FailureResult` wrappers for ADB/subprocess/SQLite |
| `safe_ui.py` | Safe Qt/UI callback decorators |
| `emergency_save.py` | Enriched `acquisition_state.json` before every stage |
| `resume_info.py` | Detect crashed runs; dashboard resume metadata |

**Crash report artifacts** (under `{device_root}/logs/`):

- `crash_report.json` — structured payload (exception, stage, collector, threads, memory)
- `traceback.txt` — full traceback text
- `acquisition_watchdog.json` — last running stage and event log
- `heartbeat.json` — worker heartbeats and stale events
- `memory_monitor.json` — periodic resource samples

**Watchdog stages tracked:**

Discovery → Inventory → Queue → Acquisition → Hashing → Evidence Registration →
Messaging Parser → Browser Parser → System Parser → Timeline → Trail

**Emergency save:**

Before each acquisition stage, `write_emergency_state()` persists:

- current stage, collector, file
- evidence count, bytes transferred
- completed stages, queue length, progress %

**Recovery flow:**

1. Uncaught exception triggers `crash_handler`
2. Crash report + traceback written
3. Watchdog records interrupted stage
4. `ExtractionManager._emergency_recovery` flushes `evidence_index.json`
5. `acquisition_state.json` marks running stage as `error`
6. Dashboard shows resume banner with last stage/collector/evidence count

**UI safety:**

- `safe_callback` / `safe_slot` wrap progress, telemetry, and refresh handlers
- QThread workers wrapped via `wrap_qthread_worker_run`
- UI exceptions are logged; `QApplication` is never terminated

**Collector isolation:**

- `BaseCollector.safe_collect()` never raises
- Failures return `status: partial` and `collector_failed: true`
- Acquisition engine continues after stage/collector errors

**Entry point:**

`main.py` calls `install_crash_handlers()` and `install_qt_exception_hook()`
before the event loop starts.

Tests: `tests/test_phase792_stability.py`.

---

*Last updated as part of Phase 7.9.2 — Crash Diagnostics & Stability Framework: global crash handler, watchdog, heartbeat, memory monitor, safe UI/process wrappers, emergency save, resume banner, and stability tests.*

---

### 4.19 WhatsApp Chat Acquisition Center (Phase 8.1)

Phase 8.1 introduces a **dedicated messaging acquisition pipeline** focused
exclusively on obtaining the maximum lawful WhatsApp chat evidence from
Android devices. It extends — but does not replace — the existing Messaging
Framework, Evidence Database, Timeline, or Trail systems.

**Module layout** (`core/chat_acquisition/`):

| Module | Role |
|--------|------|
| `chat_manager.py` | `ChatAcquisitionManager` — primary orchestrator |
| `chat_source_detector.py` | Probe every candidate WhatsApp artifact path |
| `chat_inventory.py` | Build `chat_inventory.json` summary |
| `chat_manifest.py` | Build `chat_manifest.json` with evidence linkage |
| `chat_capability.py` | Readiness/recovery/acquisition/parser scores |
| `chat_workspace.py` | Workspace layout + future plugin interfaces |
| `chat_pipeline.py` | Full staged pipeline (never aborts on failure) |
| `chat_normalizer.py` | Unified parser input format regardless of origin |

**WhatsApp source discovery** probes (never assumes paths):

- Media: Images, Video, Documents, Voice Notes, Audio, GIFs, Stickers, Status, Profile Photos, Avatars
- Databases: `msgstore.db`, `wa.db`, crypt12/14/15, WAL, SHM, journal sidecars
- Backups, Preferences, Logs, Legacy folders
- Android/media, Android/data (when accessible), `/data/data` (sandbox classification)
- WhatsApp Business package detection (future-ready)

**On-disk outputs** (`{device_root}/`):

- `chat_inventory.json` — investigator summary (installed, category status, recoverability %)
- `chat_manifest.json` — every artifact with status, evidence ID, hash, parser readiness
- `chat_acquisition_summary.json` — capability scores and recommendations
- `chat_workspace/` — staging for future Restore/Import plugins

**Capability engine scores:**

- Chat Readiness, Recovery Score, Acquisition Score
- Parser Score, Conversation Score, Evidence Score
- Actionable recommendations (Restore Workspace, parser run, media-only review)

**Pipeline stages:**

```
Discover → Inventory → Acquire → Hash → Evidence → Parser →
Conversation Builder → Timeline → Trail → Manifest
```

Each stage is isolated — a failure in one artifact or stage does not abort
the pipeline. Uses existing `WhatsAppCollector`, `MessagingEngine`, Timeline,
and Trail engines.

**Parser input normalization** (`chat_normalizer.py`):

All sources normalize to `NormalizedChatSource` with `source_type`:
`live_database`, `backup`, `encrypted_backup`, `exported_chat`, `media`,
`preferences`, `metadata`. Parsers consume acquired evidence through the
existing `ParserSource` contract — origin is transparent.

**Evidence linking:**

`chat_manifest.json` records per artifact:

- `evidence_id`, `hash_status`, `parser_ready`
- `timeline_linked`, `trail_linked`, `acquisition_source`

**Future-ready plugin interfaces** (not implemented):

- Restore Workspace, Authorized Import, Backup Import, Cloud Import, WhatsApp Business

Registered as `ChatAcquisitionPlugin` stubs in `chat_workspace.py`.

**Integration:**

`ExtractionManager.run_chat_acquisition_center()` exposes the pipeline to
the wizard and tests without changing standard acquisition profiles.

Tests: `tests/test_phase81_chat_acquisition.py`.

---

### 4.20 Temporary Forensic Connector Lifecycle (Phase 8.1.2)

Phase 8.1.2 introduces a **temporary companion application** lifecycle for
the MFT-Pro Forensic Connector (`com.mftpro.forensic.connector`). The
connector is never installed automatically — the investigator must explicitly
choose **Install** or **Skip** during device preparation in the Intelligent
Acquisition Manager.

**Acquisition order:**

```
ADB Acquisition → Connector Acquisition → Merge Evidence → Hash →
Evidence Registration → Parser → Timeline → Trail → Validation →
Diagnostics → Reports → Finalize Case
```

The connector phase runs inside `AcquisitionEngine.run()` via an optional
`connector_callback`, invoked after all ADB stages complete and **before**
hashing begins. `ConnectorLifecycleManager.collect_and_merge()` pulls the
session export from the device (with ADB fallback for contacts/SMS/call logs)
and appends entries to the shared evidence index.

**Post-acquisition uninstall:**

Only after the full workflow succeeds does the wizard prompt:

> MFT-Pro Connector was installed temporarily for this acquisition.
> Would you like to uninstall it from the device?

Default button: **Uninstall Connector**. `can_uninstall_connector()` verifies
evidence transfer, hashing, database registration, parsers, timeline, trails,
diagnostics, and reports before allowing removal. Uninstall failure is recorded
but does not fail the acquisition.

**Crash recovery:**

If acquisition terminates unexpectedly while the connector remains installed,
the dashboard shows a resume/remove prompt on next launch. The connector is
**never** auto-uninstalled during or after a failed run.

**Case record (`acquisition_summary.json`):**

| Field | Description |
|-------|-------------|
| `connector_installed` | Whether connector was on device for this run |
| `connector_version` | Installed package version |
| `installation_time` | ISO timestamp |
| `collection_start` / `collection_end` | Connector export window |
| `connector_removed` | Whether investigator chose uninstall |
| `removal_time` | ISO timestamp when removed |

**Package layout:** `core/connector/` — lifecycle, session, collector, merge,
verification, persistence. UI prompts: `ui/connector_prompts.py`.

Tests: `tests/test_phase812_connector_lifecycle.py`.

---

*Last updated as part of Phase 8.1.2 — Temporary Forensic Connector Lifecycle: explicit install/skip, session pairing, ordered acquisition, safe post-success uninstall, crash recovery, and case summary fields.*

---

### 4.21 Android Messaging Storage Research (Phase 8.1.4)

Phase 8.1.4 is **documentation only** — no acquisition engine, Timeline,
Evidence Database, or Messaging Framework changes. It produces the official
reference library for Phase 8.2+ chat collectors and parsers.

**Deliverables (`docs/`):**

| Document | Purpose |
|----------|---------|
| `ANDROID_MESSAGING_STORAGE_RESEARCH.md` | Per-app storage, artifacts, access, lawful methods |
| `MESSAGING_DATABASE_REFERENCE.md` | SQLite / WAL / export file inventory |
| `CHAT_PARSER_STRATEGY.md` | Parser, normalization, timeline, trail mapping |
| `ANDROID_STORAGE_REFERENCE.md` | Android 11–16 storage rules, OEM differences |
| `APPLICATION_STORAGE_MATRIX.md` | Master artifact matrix (ADB / Connector / Parser) |

**Applications covered:** WhatsApp, WhatsApp Business, Telegram, Signal,
Facebook Messenger, Instagram Direct, LINE, Viber, Discord, WeChat.

**Governance:** Collectors must define paths in `*_config.py` traceable to
these documents. No hardcoded paths without matrix entry.

---

*Last updated as part of Phase 8.1.4 — Android Messaging Storage Research.*

---

### 4.22 Chat Source Intelligence Engine (Phase 8.1.5)

Before any messaging parser executes, :class:`core.chat_intelligence.chat_source_engine.ChatSourceEngine`
analyzes every supported messaging application and determines the best
available acquisition source. The engine **never parses conversations** —
it decides **what** should be parsed based on evidence actually discovered
during acquisition.

**Package:** `core/chat_intelligence/`

| Module | Role |
|--------|------|
| `chat_source_engine.py` | Public API + `chat_source_report.json` writer |
| `chat_source_analyzer.py` | Per-app analysis from evidence index + discovery |
| `artifact_classifier.py` | Source type taxonomy + quality scores |
| `source_priority.py` | Priority ranking (SQLite → WAL → Backup → Export → Media) |
| `recoverability_engine.py` | Excellent … Unavailable ratings |
| `acquisition_strategy.py` | Recommended strategy (e.g. Backup + Media) |

**API:** `best_source(app)`, `recoverability(app)`, `available_sources(app)`,
`recommended_strategy(app)`.

**Integration:** Runs in :meth:`AcquisitionEngine._run_chat_source_intelligence`
immediately before the messaging parser stage. Also invoked by
:class:`core.chat_acquisition.chat_pipeline.ChatAcquisitionPipeline` before
its parser stage.

**Output:** `{device_root}/chat_source_report.json`

Tests: `tests/test_phase815_chat_source_intelligence.py`.

---

*Last updated as part of Phase 8.1.5 — Chat Source Intelligence Engine.*

---

### 4.23 WhatsApp Conversation Recovery Engine (Phase 8.2)

Phase 8.2 implements :class:`core.chat_parser.conversation_engine.WhatsAppConversationEngine`
— a source-agnostic conversation recovery layer that transforms lawfully
acquired WhatsApp evidence into reconstructed conversations.

**Package:** `core/chat_parser/`

| Module | Role |
|--------|------|
| `conversation_engine.py` | Orchestrator — consumes normalized artifacts, persists, publishes timeline |
| `conversation_builder.py` | SQLite + export parsing into `ParsedMessagingData` |
| `message_builder.py` | Message row → framework models |
| `participant_builder.py` | JID / group membership |
| `attachment_builder.py` | Evidence-index media linking |
| `reply_builder.py` | Quoted message resolution |
| `group_builder.py` | Group / community metadata |
| `call_builder.py` | Call log timeline supplements |
| `status_builder.py` | Status media catalog (metadata only) |
| `timeline_mapper.py` | `ParsedTimelineEvent` generation |
| `evidence_mapper.py` | SHA-256 / evidence_id linking |
| `normalizer.py` | Phase 8.1.5 artifact loading |
| `search.py` | Repository-backed search facade |
| `analytics.py` | Conversation summary metrics |

**Input:** Acquired evidence from `evidence_index.json` and optional
`chat_source_report.json` — never assumes decryption or sandbox access.

**Output:** Persisted conversations/messages via existing
:class:`core.messaging.conversation_builder.ConversationBuilder`; timeline
via :class:`core.messaging.engine.MessagingEngine.publish_timeline_events`;
summary at `{device_root}/whatsapp_recovery_summary.json`.

**Integration:** :class:`core.chat_acquisition.chat_pipeline.ChatAcquisitionPipeline`
parser stage invokes the recovery engine after Chat Source Intelligence.

Tests: `tests/test_phase82_whatsapp_conversation_recovery.py`.

---

*Last updated as part of Phase 8.2 — WhatsApp Conversation Recovery Engine.*

---

### 4.24 Production Acquisition Engine (Phase 8.3)

Phase 8.3 refactors the acquisition engine for **stability, performance, and
responsive UI** on real Android devices. No new forensic artifacts are added.

**Package additions:**

| Module | Role |
|--------|------|
| `stage_pipeline.py` | Seven-stage production pipeline with checkpoints |
| `scheduler.py` | Investigation-aware collector scheduling |
| `progress_engine.py` | Byte-weighted progress bands (0–5% prep … 95–100% reports) |
| `adb_cache.py` | Memoized ADB queries; sandbox short-circuit |

**Production stages:**

1. **Case Preparation** — validate case, output folders, session, logs
2. **Device Validation** — ADB, authorization, device info, storage, root (cached)
3. **Connector** — install/collect/merge **before** ADB acquisition
4. **ADB Acquisition** — scheduled collectors only; messaging before browser
5. **Evidence Registration** — hash, verify, store
6. **Parser** — messaging (+ browser when enabled), timeline, trail
7. **Reports** — validation, coverage, diagnostics

**Progress bands:**

| Stage | Percent |
|-------|---------|
| Preparation | 0–5% |
| Connector | 5–15% |
| ADB | 15–75% |
| Hash | 75–82% |
| Parser | 82–90% |
| Timeline | 90–95% |
| Reports | 95–100% |

**Scheduler rules:**

- **Chat Investigation** — WhatsApp, Telegram, Signal, Messenger, Instagram, media, downloads; **browser collectors disabled**
- **Full Logical** — all collectors; messaging runs before browser
- Collector failure returns `skipped`/`failed`/`partial` and acquisition continues

**Thread model:**

- All heavy work runs on `QThread` workers (`IntelligentAcquisitionWorker`, `CapabilityScanWorker`, `DeviceProbeWorker`, `ConnectorInstallWorker`)
- Qt UI thread updates progress only

**Checkpoints:** `acquisition_checkpoint.json` + `acquisition_state.json` after every pipeline stage for crash resume.

**Integration:** :meth:`core.acquisition.engine.AcquisitionEngine.run` orchestrates the production pipeline; :meth:`core.extraction_manager.ExtractionManager.run_intelligent_acquisition` passes `investigation_type` and capability report for lightweight pre-scan (skips full recursive inventory when wizard scan exists).

Tests: `tests/test_phase83_production_acquisition.py`.

---

### 4.25 Acquisition Workflow Optimization (Phase 8.3.1)

Phase 8.3.1 optimizes **connector UX**, **Chat Investigation scheduling**, and
**post-acquisition ordering** without adding new forensic artifact types.

**Connector workflow (`core/connector/`):**

| Module | Role |
|--------|------|
| `apk_check.py` | Sub-second local APK existence check before offering Install |
| `install_workflow.py` | Background install → launch → handshake (30s max); timing logs |
| `verification.py` | `verify_connector_export()` after connector collection |

**Connector wizard behavior:**

- APK missing → inform investigator immediately; Skip enabled; Install disabled
- Skip → synchronous `record_skip_install()` (<1s); no worker thread
- Install → `ConnectorInstallWorker` on `QThread`; UI never blocked
- Handshake timeout → **Retry**, **Skip**, **Cancel** (never auto-uninstall)
- Uninstall prompt only after **full** acquisition success

**Chat Investigation scheduler (Phase 8.3.1 whitelist):**

Enabled: WhatsApp, WhatsApp Business (via `whatsapp_media`), Telegram, Signal,
Messenger, Instagram, contacts, media, downloads.

Disabled: Chrome, Firefox, Brave, Edge, Opera, Samsung Browser (`browser_artifacts`),
system artifacts, file inventory, documents, music, device info, installed apps.

**Chat Investigation post-acquisition order** (`workflow/chat_investigation_workflow.py`):

1. Chat Source Intelligence
2. WhatsApp conversation recovery
3. Messaging parsers
4. Timeline
5. Trail reconstruction

(Browser/system parsers skipped. WhatsApp detect → discover → acquire → register
runs during ADB via `WhatsAppAcquisitionEngine`.)

**Progress telemetry (wizard):** stage, application, artifact, files, bytes,
speed, ETA, elapsed, overall + stage percent.

Tests: `tests/test_phase831_acquisition_workflow.py`.

---

*Last updated as part of Phase 8.3.1 — Acquisition Workflow Optimization.*

---

### 4.26 Production Stabilization (Phase 10.0)

Phase 10.0 stops feature development and hardens acquisition for **real Android
devices**. No new collectors, parsers, reports, or UI features.

**Goals:** every acquisition finishes; no hangs, crashes, UI freezes, infinite ADB
waits, or fabricated capability data.

| Module | Role |
|--------|------|
| `adb_safety.py` | 15s ADB timeout cap, command JSONL log, no infinite retry |
| `pipeline_audit.py` | START/END for every stage with thread, duration, warnings |
| `debug_report.py` | Live `acquisition_debug_report.json` snapshot |

**ADB safety:** every command logged with start/finish/duration/exit/stdout/stderr;
timeout cancels process and acquisition continues.

**Artifact safety:** `run_shell_path_exists` before every per-file `adb pull`;
missing paths → `Status = Missing`, continue.

**Progress:** percent derived only from completed bytes/files via
`ProductionProgressEngine` + `WeightedProgressCalculator` (shared bands).

**Watchdog:** stage duration warnings recorded; UI never blocked.

**Debug report fields:** last/current stage, collector, artifact, ADB command,
thread, progress, elapsed, memory, recent commands.

Tests: `tests/test_phase100_stabilization.py`.

---

### 4.27 Universal Android Acquisition Engine (Phase 10.1)

Phase 10.1 is the **final acquisition-engine phase** before WhatsApp parser work.
It generalizes Motorola-tested acquisition into a production-grade framework that
adapts to Android version, manufacturer, storage layout, and app sandbox paths.

**No redesign** of Evidence DB, Timeline, Reports, Messaging parsers, or UI layout.

| Module | Role |
|--------|------|
| `core/android/android_profile.py` | `AndroidProfile` — device identity + capabilities used everywhere |
| `core/android/manufacturer_profiles.py` | Samsung, Motorola, Pixel, Xiaomi, OnePlus, Oppo, Vivo, Realme, Nothing |
| `core/android/version_profiles.py` | Android 10–15 behaviour + test matrix |
| `core/android/capability_matrix.py` | Per-collector support evaluation |
| `core/android/storage_profiles.py` | `StorageLayout`, `StorageVolume` models |
| `core/android/storage_discovery.py` | Dynamic internal/adopted/removable storage discovery |
| `core/android/path_providers.py` | WhatsApp/Telegram/Signal/Browser path providers |
| `core/android/compatibility_engine.py` | Builds profile + storage; concurrent ADB probes |
| `core/android/acquisition_planner.py` | Pre-acquisition plan (`acquisition_plan.json`) |
| `core/android/compatibility_report.py` | Device compatibility report writer |
| `core/android/plan_progress.py` | Progress from planned vs completed bytes/files |

**Acquisition flow (engine):**

1. `CompatibilityEngine.build()` → `AndroidProfile`
2. `discover_storage()` → `StorageLayout` (no hardcoded `/storage/emulated/0` only)
3. Discovery inventory uses layout-derived paths
4. `AcquisitionPlanner.build()` + `enrich_from_discovery()` → plan written before collectors
5. `compatibility_report.json` generated
6. Collectors use path providers via `CollectorContext.android_profile` / `storage_layout`
7. Progress uses `PlanProgressCalculator` (plan bytes/files, no hardcoded %)

**Collector rule (unchanged):** Discover → Exists? → Acquire → Validate → Hash → Evidence → Done; Missing → Continue (never abort pipeline).

**ADB optimization:** `ADBCache` extended for getprop, mount, users, external storage.

Tests: `tests/test_phase101_universal_android.py`.

---

*Last updated as part of Phase 10.1 — Universal Android Acquisition Engine.*
