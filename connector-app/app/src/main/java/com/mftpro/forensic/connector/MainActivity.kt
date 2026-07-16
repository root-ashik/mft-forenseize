package com.mftpro.forensic.connector

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity

class MainActivity : AppCompatActivity() {
    private lateinit var statusText: TextView
    private lateinit var permissionText: TextView

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { updatePermissionStatus() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        statusText = findViewById(R.id.statusText)
        permissionText = findViewById(R.id.permissionText)
        findViewById<Button>(R.id.grantButton).setOnClickListener { requestMissingPermissions() }
        findViewById<Button>(R.id.settingsButton).setOnClickListener { openAppSettings() }
        statusText.text = getString(R.string.status_idle)
        updatePermissionStatus()
    }

    override fun onResume() {
        super.onResume()
        updatePermissionStatus()
    }

    private fun requestMissingPermissions() {
        val missing = PermissionHelper.missingRuntimePermissions(this)
        if (missing.isEmpty()) {
            permissionText.text = getString(R.string.permissions_all_granted)
            Toast.makeText(this, R.string.permissions_all_granted, Toast.LENGTH_SHORT).show()
            return
        }
        statusText.text = getString(R.string.permissions_requesting, missing.size)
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
        if (missing.isEmpty()) {
            statusText.text = getString(R.string.status_ready)
        } else {
            statusText.text = getString(R.string.status_permissions_needed)
        }
    }
}
