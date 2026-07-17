package com.mftpro.forensic.connector

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.Build
import android.os.Environment
import android.os.IBinder
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File

class ExportService : Service() {
    private val scope = CoroutineScope(Dispatchers.IO + Job())
    private val notificationId = 41001

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val sessionId = intent?.getStringExtra(EXTRA_SESSION_ID) ?: ""
        val exportPath = intent?.getStringExtra(EXTRA_EXPORT_PATH) ?: ""
        startForeground(notificationId, buildNotification(getString(R.string.export_running)))
        scope.launch {
            val exportDir = ExportPaths.resolveExportDir(this@ExportService, exportPath)
            exportDir.mkdirs()
            var result: ExportEngine.ExportResult? = null
            var failure: String? = null
            try {
                result = ExportEngine(this@ExportService).runExport(exportDir)
                updateNotification(
                    getString(R.string.export_complete) + " (${result.filesWritten} files)",
                )
            } catch (ex: Exception) {
                failure = ex.message ?: "export failed"
                updateNotification("Export failed")
                writeFailureMarker(exportDir, sessionId, failure)
            } finally {
                stopForeground(STOP_FOREGROUND_DETACH)
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    private fun writeFailureMarker(exportDir: File, sessionId: String, error: String) {
        val payload = JSONObject()
            .put("status", "error")
            .put("error", error)
            .put("session_id", sessionId)
        try {
            File(exportDir, "export_complete.json").writeText(payload.toString(2))
        } catch (_: Exception) {
        }
        ExportPaths.mirrorCompletionMarker(sessionId, payload)
    }

    private fun buildNotification(text: String): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                getString(R.string.export_channel_name),
                NotificationManager.IMPORTANCE_LOW,
            )
            channel.description = getString(R.string.export_channel_desc)
            manager.createNotificationChannel(channel)
        }
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setSmallIcon(R.drawable.ic_launcher_foreground)
            .setOngoing(true)
            .build()
    }

    private fun updateNotification(text: String) {
        val manager = getSystemService(NotificationManager::class.java)
        manager.notify(notificationId, buildNotification(text))
    }

    companion object {
        const val CHANNEL_ID = "mft_connector_export"
        const val EXTRA_SESSION_ID = "session_id"
        const val EXTRA_EXPORT_PATH = "export_path"
        const val EXTRA_CASE_NUMBER = "case_number"
        const val EXTRA_DEVICE_ID = "device_id"
    }
}
