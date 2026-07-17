package com.mftpro.forensic.connector

import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.content.ContextCompat

object ExportTrigger {
    fun startExport(context: Context, intent: Intent) {
        val sessionId = intent.getStringExtra(ExportService.EXTRA_SESSION_ID) ?: return
        val exportPath = intent.getStringExtra(ExportService.EXTRA_EXPORT_PATH) ?: ""
        val serviceIntent = Intent(context, ExportService::class.java).apply {
            putExtra(ExportService.EXTRA_SESSION_ID, sessionId)
            putExtra(ExportService.EXTRA_EXPORT_PATH, exportPath)
            putExtra(ExportService.EXTRA_CASE_NUMBER, intent.getStringExtra(ExportService.EXTRA_CASE_NUMBER))
            putExtra(ExportService.EXTRA_DEVICE_ID, intent.getStringExtra(ExportService.EXTRA_DEVICE_ID))
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ContextCompat.startForegroundService(context, serviceIntent)
        } else {
            context.startService(serviceIntent)
        }
    }
}
