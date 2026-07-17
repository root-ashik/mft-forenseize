package com.mftpro.forensic.connector

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream

/**
 * Best-effort browser database export via run-as (works when the browser package is debuggable).
 * Exported History databases are copied under exportDir/browser/{app_key}/ for desktop parsing.
 */
object BrowserExporter {
    private data class BrowserTarget(val packageName: String, val appKey: String, val relativePaths: List<String>)

    private val TARGETS = listOf(
        BrowserTarget(
            "com.android.chrome",
            "chrome",
            listOf(
                "app_chrome/Default/History",
                "app_defaultprofile/Default/History",
            ),
        ),
        BrowserTarget(
            "com.microsoft.emmx",
            "edge",
            listOf(
                "app_chrome/Default/History",
                "app_defaultprofile/Default/History",
            ),
        ),
        BrowserTarget(
            "com.brave.browser",
            "brave",
            listOf(
                "app_chrome/Default/History",
                "app_defaultprofile/Default/History",
            ),
        ),
        BrowserTarget(
            "com.sec.android.app.sbrowser",
            "samsung_internet",
            listOf(
                "app_sbrowser/Default/History",
                "app_chrome/Default/History",
                "app_defaultprofile/Default/History",
            ),
        ),
    )

    fun collect(exportDir: File): JSONObject {
        val browserDir = File(exportDir, "browser")
        browserDir.mkdirs()
        val exported = JSONArray()
        val errors = JSONArray()

        for (target in TARGETS) {
            var copied = false
            for (relativePath in target.relativePaths) {
                val fileName = File(relativePath).name
                val destination = File(browserDir, "${target.appKey}/$fileName")
                destination.parentFile?.mkdirs()
                val bytes = copyViaRunAs(target.packageName, relativePath)
                if (bytes != null && bytes.size >= 32) {
                    FileOutputStream(destination).use { it.write(bytes) }
                    exported.put(
                        JSONObject()
                            .put("app_key", target.appKey)
                            .put("package", target.packageName)
                            .put("relative_path", relativePath)
                            .put("local_name", destination.name)
                            .put("bytes", bytes.size),
                    )
                    copied = true
                    break
                }
            }
            if (!copied) {
                errors.put("${target.appKey}: History database not accessible (sandbox / not debuggable)")
            }
        }

        return JSONObject()
            .put("exported", exported)
            .put("errors", errors)
            .put("count", exported.length())
    }

    private fun copyViaRunAs(packageName: String, relativePath: String): ByteArray? {
        return try {
            val process = ProcessBuilder("run-as", packageName, "cat", relativePath)
                .redirectErrorStream(true)
                .start()
            val output = process.inputStream.readBytes()
            val exit = process.waitFor()
            if (exit != 0 || output.isEmpty()) null else output
        } catch (_: Exception) {
            null
        }
    }
}
