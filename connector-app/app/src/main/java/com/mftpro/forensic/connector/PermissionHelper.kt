package com.mftpro.forensic.connector

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Environment
import androidx.core.content.ContextCompat
import org.json.JSONObject

object PermissionHelper {
    /** Permissions that Android can prompt for at runtime (dangerous / special runtime). */
    val RUNTIME: Array<String> = buildList {
        add(Manifest.permission.READ_CONTACTS)
        add(Manifest.permission.READ_SMS)
        add(Manifest.permission.READ_CALL_LOG)
        add(Manifest.permission.READ_PHONE_STATE)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            add(Manifest.permission.READ_MEDIA_IMAGES)
            add(Manifest.permission.READ_MEDIA_VIDEO)
            add(Manifest.permission.READ_MEDIA_AUDIO)
            add(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            add(Manifest.permission.READ_EXTERNAL_STORAGE)
        }
    }.toTypedArray()

    /** Backward-compatible alias used by MainActivity. */
    val REQUIRED: Array<String>
        get() = RUNTIME

    fun missingRuntimePermissions(context: Context): List<String> =
        RUNTIME.filter {
            ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED
        }

    fun hasAllRequired(context: Context): Boolean = missingRuntimePermissions(context).isEmpty()

    fun hasPermission(context: Context, permission: String): Boolean =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    fun permissionLabel(permission: String): String = when (permission) {
        Manifest.permission.READ_CONTACTS -> "Contacts"
        Manifest.permission.READ_SMS -> "SMS"
        Manifest.permission.READ_CALL_LOG -> "Call logs"
        Manifest.permission.READ_PHONE_STATE -> "Phone state"
        Manifest.permission.READ_MEDIA_IMAGES -> "Photos"
        Manifest.permission.READ_MEDIA_VIDEO -> "Videos"
        Manifest.permission.READ_MEDIA_AUDIO -> "Audio"
        Manifest.permission.READ_EXTERNAL_STORAGE -> "Storage"
        Manifest.permission.POST_NOTIFICATIONS -> "Notifications"
        else -> permission.removePrefix("android.permission.")
    }
}

object ExportPaths {
    const val EXPORT_ROOT = "mft_export"
    const val PUBLIC_EXPORT_ROOT = "mft_pro_connector"

    fun resolveExportDir(context: Context, exportPath: String?): java.io.File {
        if (!exportPath.isNullOrBlank()) {
            val normalized = exportPath.removePrefix("/sdcard/").removePrefix("storage/emulated/0/")
            val external = context.getExternalFilesDir(null)
            if (external != null && normalized.startsWith("Android/data/${context.packageName}/files/")) {
                val relative = normalized.removePrefix("Android/data/${context.packageName}/files/")
                return java.io.File(external, relative)
            }
            if (exportPath.startsWith("/")) {
                return java.io.File(exportPath)
            }
        }
        return java.io.File(context.getExternalFilesDir(null), EXPORT_ROOT)
    }

    fun mirrorCompletionMarker(sessionId: String, payload: JSONObject) {
        if (sessionId.isBlank()) return
        try {
            val downloads = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            val publicDir = java.io.File(downloads, "$PUBLIC_EXPORT_ROOT/$sessionId")
            publicDir.mkdirs()
            java.io.File(publicDir, "export_complete.json").writeText(payload.toString(2))
        } catch (_: Exception) {
        }
    }
}
