# MFT-Pro Forensic Connector (Android)

Temporary companion app installed on the suspect device during MFT-Pro acquisition.

## Package

- `com.mftpro.forensic.connector`
- Version `1.0.0`
- Bundled output: `assets/connector/mft-pro-connector.apk`

## What it collects

When MFT-Pro sends a `PAIR_SESSION` broadcast, the app exports JSON artifacts to:

`/sdcard/Android/data/com.mftpro.forensic.connector/files/mft_export/<session_id>/`

| File | Content |
|------|---------|
| `contacts.json` | Device contacts |
| `sms.json` | SMS messages |
| `call_logs.json` | Call history |
| `application_metadata.json` | Installed apps |
| `mediastore_metadata.json` | Images/videos/audio |
| `deleted_media_metadata.json` | Trashed/pending media |
| `device_information.json` | Device profile |
| `export_complete.json` | Completion marker for desktop pull |

## Build (Windows)

Requirements: Android Studio or Android SDK + JDK 17.

```powershell
.\scripts\build_connector_apk.ps1
```

This copies the release APK into `assets/connector/mft-pro-connector.apk`.

## Device permissions

After install, open the connector app once on the phone and tap **Grant Permissions** so contacts, SMS, call logs, and media can be collected.

## Lifecycle

1. MFT-Pro wizard → **Install** connector
2. Normal ADB acquisition runs
3. Connector export runs and desktop pulls files
4. On 100% success → uninstall prompt → **Uninstall Connector** removes the app
