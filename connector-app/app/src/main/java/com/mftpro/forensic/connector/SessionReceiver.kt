package com.mftpro.forensic.connector

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.content.ContextCompat

class SessionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_PAIR_SESSION) return
        val pendingResult = goAsync()
        try {
            val sessionId = intent.getStringExtra("session_id") ?: return
            val exportPath = intent.getStringExtra("export_path") ?: ""
            val serviceIntent = Intent(context, ExportService::class.java).apply {
                putExtra(ExportService.EXTRA_SESSION_ID, sessionId)
                putExtra(ExportService.EXTRA_EXPORT_PATH, exportPath)
                putExtra(ExportService.EXTRA_CASE_NUMBER, intent.getStringExtra("case_number"))
                putExtra(ExportService.EXTRA_DEVICE_ID, intent.getStringExtra("device_id"))
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ContextCompat.startForegroundService(context, serviceIntent)
            } else {
                context.startService(serviceIntent)
            }
        } finally {
            pendingResult.finish()
        }
    }

    companion object {
        const val ACTION_PAIR_SESSION = "com.mftpro.forensic.connector.PAIR_SESSION"
    }
}
