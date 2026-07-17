package com.mftpro.forensic.connector

import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.Build
import android.provider.CallLog
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.provider.Telephony
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

class ExportEngine(private val context: Context) {

    data class ExportResult(
        val artifacts: List<String>,
        val filesWritten: Int,
        val errors: List<String>,
    )

    fun runExport(exportDir: File): ExportResult {
        exportDir.mkdirs()
        val artifacts = mutableListOf<String>()
        val errors = mutableListOf<String>()
        var filesWritten = 0

        fun writeArtifact(name: String, block: () -> JSONObject): Boolean {
            return try {
                val payload = block()
                val file = File(exportDir, name)
                file.writeText(payload.toString(2))
                artifacts.add(name.removeSuffix(".json"))
                filesWritten += 1
                true
            } catch (ex: Exception) {
                errors.add("$name: ${ex.message}")
                false
            }
        }

        writeArtifact("device_information.json") { collectDeviceInfo() }
        writeArtifact("contacts.json") { collectContacts() }
        writeArtifact("sms.json") { collectSms() }
        writeArtifact("call_logs.json") { collectCallLogs() }
        writeArtifact("application_metadata.json") { collectInstalledApps() }
        writeArtifact("mediastore_metadata.json") { collectMediaStore(includeDeleted = false) }
        writeArtifact("deleted_media_metadata.json") { collectMediaStore(includeDeleted = true) }
        writeArtifact("notification_history.json") { collectNotificationHistory() }
        writeArtifact("usage_statistics.json") { collectUsageStats() }
        writeArtifact("browser_artifacts.json") { BrowserExporter.collect(exportDir) }

        val complete = JSONObject()
            .put("status", "success")
            .put("artifacts", JSONArray(artifacts))
            .put("files_written", filesWritten)
            .put("errors", JSONArray(errors))
            .put("export_path", exportDir.absolutePath)
        File(exportDir, "export_complete.json").writeText(complete.toString(2))
        ExportPaths.mirrorCompletionMarker(exportDir.name, complete)
        filesWritten += 1

        return ExportResult(artifacts, filesWritten, errors)
    }

    private fun collectDeviceInfo(): JSONObject {
        val payload = JSONObject()
        payload.put("manufacturer", Build.MANUFACTURER)
        payload.put("model", Build.MODEL)
        payload.put("device", Build.DEVICE)
        payload.put("brand", Build.BRAND)
        payload.put("android_version", Build.VERSION.RELEASE)
        payload.put("sdk_int", Build.VERSION.SDK_INT)
        payload.put("security_patch", if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) Build.VERSION.SECURITY_PATCH else "")
        payload.put("serial", safeDeviceSerial())
        payload.put("android_id", Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID))
        return payload.put("collected_at", System.currentTimeMillis())
    }

    private fun safeDeviceSerial(): String {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                if (PermissionHelper.hasPermission(context, android.Manifest.permission.READ_PHONE_STATE)) {
                    Build.getSerial()
                } else {
                    "permission_denied"
                }
            } else {
                @Suppress("DEPRECATION")
                Build.SERIAL
            }
        } catch (_: SecurityException) {
            "restricted"
        } catch (_: Exception) {
            "unknown"
        }
    }

    private fun collectContacts(): JSONObject {
        val rows = JSONArray()
        if (!PermissionHelper.hasAllRequired(context)) {
            return JSONObject().put("contacts", rows).put("error", "permission_denied")
        }
        val uri = ContactsContract.Contacts.CONTENT_URI
        query(uri, arrayOf(
            ContactsContract.Contacts._ID,
            ContactsContract.Contacts.DISPLAY_NAME,
            ContactsContract.Contacts.HAS_PHONE_NUMBER,
        )) { cursor ->
            val id = cursor.getLong(0)
            val name = cursor.getString(1) ?: ""
            val row = JSONObject()
                .put("contact_id", id)
                .put("display_name", name)
            if (cursor.getInt(2) > 0) {
                val phones = JSONArray()
                val phoneUri = ContactsContract.CommonDataKinds.Phone.CONTENT_URI
                val selection = "${ContactsContract.CommonDataKinds.Phone.CONTACT_ID}=?"
                query(phoneUri, arrayOf(
                    ContactsContract.CommonDataKinds.Phone.NUMBER,
                    ContactsContract.CommonDataKinds.Phone.TYPE,
                ), selection, arrayOf(id.toString())) { phoneCursor ->
                    phones.put(
                        JSONObject()
                            .put("number", phoneCursor.getString(0) ?: "")
                            .put("type", phoneCursor.getInt(1)),
                    )
                }
                row.put("phones", phones)
            }
            rows.put(row)
        }
        return JSONObject().put("contacts", rows).put("count", rows.length())
    }

    private fun collectSms(): JSONObject {
        val rows = JSONArray()
        if (!PermissionHelper.hasPermission(context, android.Manifest.permission.READ_SMS)) {
            return JSONObject()
                .put("messages", rows)
                .put("count", 0)
                .put("error", "permission_denied: SMS")
        }
        val uri = Telephony.Sms.CONTENT_URI
        query(uri, arrayOf(
            Telephony.Sms._ID,
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
            Telephony.Sms.TYPE,
        )) { cursor ->
            rows.put(
                JSONObject()
                    .put("id", cursor.getLong(0))
                    .put("address", cursor.getString(1) ?: "")
                    .put("body", cursor.getString(2) ?: "")
                    .put("date", cursor.getLong(3))
                    .put("type", cursor.getInt(4)),
            )
        }
        return JSONObject().put("messages", rows).put("count", rows.length())
    }

    private fun collectCallLogs(): JSONObject {
        val rows = JSONArray()
        if (!PermissionHelper.hasPermission(context, android.Manifest.permission.READ_CALL_LOG)) {
            return JSONObject()
                .put("calls", rows)
                .put("count", 0)
                .put("error", "permission_denied: Call logs")
        }
        query(CallLog.Calls.CONTENT_URI, arrayOf(
            CallLog.Calls._ID,
            CallLog.Calls.NUMBER,
            CallLog.Calls.CACHED_NAME,
            CallLog.Calls.DATE,
            CallLog.Calls.DURATION,
            CallLog.Calls.TYPE,
        )) { cursor ->
            rows.put(
                JSONObject()
                    .put("id", cursor.getLong(0))
                    .put("number", cursor.getString(1) ?: "")
                    .put("name", cursor.getString(2) ?: "")
                    .put("date", cursor.getLong(3))
                    .put("duration", cursor.getLong(4))
                    .put("type", cursor.getInt(5)),
            )
        }
        return JSONObject().put("calls", rows).put("count", rows.length())
    }

    private fun collectInstalledApps(): JSONObject {
        val rows = JSONArray()
        val packages = context.packageManager.getInstalledPackages(0)
        for (pkg in packages) {
            val appInfo = pkg.applicationInfo ?: continue
            val label = context.packageManager.getApplicationLabel(appInfo).toString()
            rows.put(
                JSONObject()
                    .put("package_name", pkg.packageName)
                    .put("app_label", label)
                    .put("version_name", pkg.versionName ?: "")
                    .put("first_install_time", pkg.firstInstallTime)
                    .put("last_update_time", pkg.lastUpdateTime)
                    .put("system_app", (appInfo.flags and android.content.pm.ApplicationInfo.FLAG_SYSTEM) != 0),
            )
        }
        return JSONObject().put("applications", rows).put("count", rows.length())
    }

    private fun collectMediaStore(includeDeleted: Boolean): JSONObject {
        val needsMediaPermission = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
        if (needsMediaPermission && !PermissionHelper.hasAllRequired(context)) {
            return JSONObject()
                .put("images", JSONArray())
                .put("videos", JSONArray())
                .put("audio", JSONArray())
                .put("include_deleted", includeDeleted)
                .put("count", 0)
                .put("error", "permission_denied: Media")
        }
        val images = collectMediaBucket(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, includeDeleted)
        val videos = collectMediaBucket(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, includeDeleted)
        val audio = collectMediaBucket(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, includeDeleted)
        return JSONObject()
            .put("images", images)
            .put("videos", videos)
            .put("audio", audio)
            .put("include_deleted", includeDeleted)
            .put("count", images.length() + videos.length() + audio.length())
    }

    private fun collectMediaBucket(uri: Uri, includeDeleted: Boolean): JSONArray {
        val rows = JSONArray()
        val projection = mutableListOf(
            MediaStore.MediaColumns._ID,
            MediaStore.MediaColumns.DISPLAY_NAME,
            MediaStore.MediaColumns.DATA,
            MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.DATE_MODIFIED,
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            projection.add(MediaStore.MediaColumns.IS_PENDING)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            projection.add(MediaStore.MediaColumns.IS_TRASHED)
        }
        query(uri, projection.toTypedArray()) { cursor ->
            val path = cursor.getString(cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DATA)) ?: ""
            val pending = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val idx = cursor.getColumnIndex(MediaStore.MediaColumns.IS_PENDING)
                idx >= 0 && cursor.getInt(idx) == 1
            } else false
            val trashed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val idx = cursor.getColumnIndex(MediaStore.MediaColumns.IS_TRASHED)
                idx >= 0 && cursor.getInt(idx) == 1
            } else {
                path.contains(".Trash", ignoreCase = true) || path.contains("LOST.DIR", ignoreCase = true)
            }
            if (!includeDeleted && (pending || trashed)) return@query
            if (includeDeleted && !(pending || trashed || path.contains("trash", ignoreCase = true))) return@query
            rows.put(
                JSONObject()
                    .put("id", cursor.getLong(cursor.getColumnIndexOrThrow(MediaStore.MediaColumns._ID)))
                    .put("display_name", cursor.getString(cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DISPLAY_NAME)) ?: "")
                    .put("path", path)
                    .put("size", cursor.getLong(cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)))
                    .put("modified", cursor.getLong(cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_MODIFIED)))
                    .put("is_pending", pending)
                    .put("is_trashed", trashed),
            )
        }
        return rows
    }

    private fun collectNotificationHistory(): JSONObject {
        val rows = JSONArray()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            rows.put(JSONObject().put("note", "Notification listener requires user-enabled access"))
        }
        return JSONObject().put("notifications", rows)
    }

    private fun collectUsageStats(): JSONObject {
        val rows = JSONArray()
        return JSONObject().put("usage", rows).put("note", "Enable usage access in settings for full statistics")
    }

    private fun query(
        uri: Uri,
        projection: Array<String>,
        selection: String? = null,
        selectionArgs: Array<String>? = null,
        block: (Cursor) -> Unit,
    ) {
        try {
            context.contentResolver.query(uri, projection, selection, selectionArgs, null)?.use { cursor ->
                while (cursor.moveToNext()) {
                    block(cursor)
                }
            }
        } catch (_: SecurityException) {
        } catch (_: Exception) {
        }
    }
}
