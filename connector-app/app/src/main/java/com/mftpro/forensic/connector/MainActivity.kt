package com.mftpro.forensic.connector

import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

class MainActivity : AppCompatActivity() {
    private lateinit var statusText: TextView
    private lateinit var permissionText: TextView
    private var permissionRequestAttempted = false

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { _ ->
        updatePermissionStatus()
        val stillMissing = PermissionHelper.missingRuntimePermissions(this)
        if (stillMissing.isEmpty()) {
            Toast.makeText(this, R.string.permissions_all_granted, Toast.LENGTH_LONG).show()
            return@registerForActivityResult
        }
        val labels = stillMissing.joinToString(", ") { PermissionHelper.permissionLabel(it) }
        Toast.makeText(
            this,
            getString(R.string.permissions_still_missing, labels),
            Toast.LENGTH_LONG,
        ).show()
        val permanentlyDenied = stillMissing.any { permission ->
            ContextCompat.checkSelfPermission(this, permission) != PackageManager.PERMISSION_GRANTED &&
                !shouldShowRequestPermissionRationale(permission) &&
                permissionRequestAttempted
        }
        if (permanentlyDenied) {
            Toast.makeText(this, R.string.permissions_open_settings_hint, Toast.LENGTH_LONG).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        statusText = findViewById(R.id.statusText)
        permissionText = findViewById(R.id.permissionText)
        findViewById<Button>(R.id.grantButton).setOnClickListener { requestMissingPermissions() }
        findViewById<Button>(R.id.settingsButton).setOnClickListener { openAppSettings() }
        statusText.text = getString(R.string.status_idle)
        updatePermissionStatus()
        handleExportIntent(intent)
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        handleExportIntent(intent)
    }

    private fun handleExportIntent(intent: Intent?) {
        if (intent?.action != SessionReceiver.ACTION_PAIR_SESSION) return
        statusText.text = getString(R.string.status_exporting)
        ExportTrigger.startExport(this, intent)
    }

    override fun onResume() {
        super.onResume()
        updatePermissionStatus()
    }

    private fun requestMissingPermissions() {
        val missing = PermissionHelper.missingRuntimePermissions(this)
        if (missing.isEmpty()) {
            permissionText.text = getString(R.string.permissions_all_granted)
            statusText.text = getString(R.string.status_ready)
            Toast.makeText(this, R.string.permissions_all_granted, Toast.LENGTH_LONG).show()
            return
        }
        val labels = missing.joinToString(", ") { PermissionHelper.permissionLabel(it) }
        permissionText.text = getString(R.string.permissions_missing, labels)
        statusText.text = getString(R.string.permissions_requesting, missing.size)
        Toast.makeText(
            this,
            getString(R.string.permissions_requesting_toast, labels),
            Toast.LENGTH_LONG,
        ).show()
        permissionRequestAttempted = true
        permissionLauncher.launch(missing.toTypedArray())
    }

    private fun openAppSettings() {
        val intent = Intent(
            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.fromParts("package", packageName, null),
        )
        startActivity(intent)
    }

    private fun updatePermissionStatus() {
        val missing = PermissionHelper.missingRuntimePermissions(this)
        permissionText.text = if (missing.isEmpty()) {
            getString(R.string.permissions_all_granted)
        } else {
            val labels = missing.joinToString(", ") { PermissionHelper.permissionLabel(it) }
            getString(R.string.permissions_missing, labels)
        }
        statusText.text = if (missing.isEmpty()) {
            getString(R.string.status_ready)
        } else {
            getString(R.string.status_permissions_needed)
        }
    }
}
