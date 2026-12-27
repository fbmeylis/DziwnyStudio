package com.fbmeylis.dziwnystudio

import android.content.Context
import android.content.Intent
import androidx.core.content.ContextCompat
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.net.InetSocketAddress
import java.net.Socket
import java.security.SecureRandom
import java.util.zip.ZipInputStream

/** Runs the studio (the same Python code as on the Mac) inside the app and tells who is waiting when it is ready. */
object Studio {
    const val PORT = 5077
    private lateinit var app: Context
    private var phone: PyObject? = null
    private var started = false
    private val waiting = mutableListOf<(String?) -> Unit>()
    lateinit var secret: String
        private set
    val root: File get() = File(app.filesDir, "studio")

    @Synchronized
    fun start(context: Context, tests: String, ready: (String?) -> Unit) {
        app = context.applicationContext
        if (phone != null) return ready(null)
        waiting += ready
        if (started) return
        started = true
        secret = if (tests.isEmpty()) ByteArray(24).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) } else "test"
        Thread {
            val problem = try { run(tests); null } catch (e: Throwable) { e.printStackTrace(); e.toString() }
            synchronized(this) {
                if (problem != null) started = false
                waiting.forEach { it(problem) }
                waiting.clear()
            }
        }.start()
    }

    private fun run(tests: String) {
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val python = Python.getInstance()
        python.getModule("sys")["path"]!!.callAttr("insert", 0, unpack().path)
        val module = python.getModule("phone")
        module.callAttr("start", root.path, File(app.applicationInfo.nativeLibraryDir, "libffmpeg.so").path, secret, tests)
        module.callAttr("when_working", Work)
        for (i in 1..100) {
            try { Socket().use { it.connect(InetSocketAddress("127.0.0.1", PORT), 300) }; break } catch (e: java.io.IOException) { Thread.sleep(100) }
        }
        phone = module
        if (now().isNotEmpty()) Work.begin()
    }

    /** The code is unpacked once for every version of the app. */
    private fun unpack(): File {
        val home = File(app.filesDir, "code")
        val folder = File(home, "v${BuildConfig.VERSION_CODE}-${app.packageManager.getPackageInfo(app.packageName, 0).lastUpdateTime}")
        if (folder.exists()) return folder
        home.deleteRecursively()
        val fresh = File(home, "new").apply { mkdirs() }
        ZipInputStream(app.assets.open("studio.zip")).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                val target = File(fresh, entry.name)
                check(target.canonicalPath.startsWith(fresh.canonicalPath))
                if (entry.isDirectory) target.mkdirs() else { target.parentFile!!.mkdirs(); target.outputStream().use { zip.copyTo(it) } }
            }
        }
        check(fresh.renameTo(folder))
        return folder
    }

    fun opened() { phone?.callAttr("opened") }
    fun now(): String = phone?.callAttr("now")?.toString() ?: ""
    fun finished(since: Double): List<List<String>> =
        (phone?.callAttr("finished", since)?.toString() ?: "").lines().filter { it.isNotEmpty() }.map { it.split("\t") }

    /** Python calls this when a video begins, so that Android lets it go on with the app in the background. */
    object Work {
        @Suppress("unused")
        fun begin() {
            try {
                ContextCompat.startForegroundService(app, Intent(app, WorkService::class.java))
            } catch (e: IllegalStateException) {
                e.printStackTrace()                     // not allowed right now; the work itself goes on while the app is open
            }
        }
    }
}
