package com.mftpro.forensic.connector

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class SessionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_PAIR_SESSION) return
        val pendingResult = goAsync()
        try {
            ExportTrigger.startExport(context, intent)
        } finally {
            pendingResult.finish()
        }
    }

    companion object {
        const val ACTION_PAIR_SESSION = "com.mftpro.forensic.connector.PAIR_SESSION"
    }
}
