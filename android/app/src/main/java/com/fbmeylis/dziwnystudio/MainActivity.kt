package com.fbmeylis.dziwnystudio

import android.Manifest
import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.view.Gravity
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.FileProvider
import java.io.File

class MainActivity : ComponentActivity() {
    private lateinit var frame: FrameLayout
    private var web: WebView? = null
    private var chosen: ValueCallback<Array<Uri>>? = null
    private val pick = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        chosen?.onReceiveValue(if (uri == null) null else arrayOf(uri))
        chosen = null
    }
    private val askToNotify = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        frame = FrameLayout(this)
        setContentView(frame)
        wait("Starting…", true)
        onBackPressedDispatcher.addCallback(this) {
            val page = web
            if (page == null) moveTaskToBack(true)
            else page.evaluateJavascript("window.goBack ? goBack() : false") { if (it != "true") moveTaskToBack(true) }
        }
        val tests = if (BuildConfig.DEBUG) intent.getStringExtra("tests") ?: "" else ""
        Studio.start(this, tests) { problem ->
            if (problem == null && state == null) Studio.opened()
            runOnUiThread { if (isDestroyed) Unit else if (problem == null) show() else wait("Dziwny Studio could not start.\n\n$problem", false) }
        }
    }

    override fun onStart() { super.onStart(); visible = true }
    override fun onStop() { visible = false; super.onStop() }
    override fun onDestroy() { web?.destroy(); super.onDestroy() }

    private fun wait(text: String, busy: Boolean) {
        frame.removeAllViews()
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(80, 0, 80, 0) }
        fun line(words: String, size: Float, bold: Boolean) = box.addView(TextView(this).apply {
            this.text = words; textSize = size; gravity = Gravity.CENTER; setTextColor(getColor(R.color.ink)); setPadding(0, 0, 0, 28)
            if (bold) typeface = Typeface.DEFAULT_BOLD
        })
        line("Dziwny Studio", 24f, true)
        line(text, 15f, false)
        if (busy) box.addView(ProgressBar(this))
        frame.addView(box, FrameLayout.LayoutParams(-1, -1))
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun show() {
        val page = WebView(this)
        page.setBackgroundColor(getColor(R.color.paper))
        page.settings.apply { javaScriptEnabled = true; domStorageEnabled = true; mediaPlaybackRequiresUserGesture = false; textZoom = 100 }
        page.addJavascriptInterface(Bridge(), "Phone")
        if (BuildConfig.DEBUG) WebView.setWebContentsDebuggingEnabled(true)
        page.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (request.url.host == "localhost" && request.url.port == Studio.PORT) return false
                open(Intent(Intent.ACTION_VIEW, request.url))       // sources and other websites open in the browser
                return true
            }
        }
        page.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                chosen?.onReceiveValue(null)
                chosen = callback
                pick.launch("video/*")
                return true
            }
        }
        page.loadUrl("http://localhost:${Studio.PORT}/enter/${Studio.secret}")
        web = page
        frame.removeAllViews()
        frame.addView(page, FrameLayout.LayoutParams(-1, -1))
    }

    private fun open(intent: Intent): Boolean = try { startActivity(intent); true } catch (e: ActivityNotFoundException) { false }

    private fun say(text: String) = runOnUiThread { Toast.makeText(this, text, Toast.LENGTH_LONG).show() }

    /** What the page can ask the phone to do. Only the studio's own page is ever shown in this app. */
    inner class Bridge {
        @JavascriptInterface
        fun version(): Int = BuildConfig.VERSION_CODE

        @JavascriptInterface
        fun canNotify() {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                runOnUiThread { askToNotify.launch(Manifest.permission.POST_NOTIFICATIONS) }
        }

        @JavascriptInterface
        fun claude(text: String) = runOnUiThread {
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)
            if (!open(Intent(send).setPackage("com.anthropic.claude"))) open(Intent.createChooser(send, "Send to Claude"))
        }

        @JavascriptInterface
        fun save(id: String, kind: String, title: String) {
            Thread {
                try {
                    val row = ContentValues().apply {
                        put(MediaStore.Video.Media.DISPLAY_NAME, fileName(title, kind))
                        put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
                        put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/Dziwny Studio")
                    }
                    val uri = contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, row)!!
                    contentResolver.openOutputStream(uri)!!.use { out -> video(id, kind).inputStream().use { it.copyTo(out) } }
                    say("Saved in Movies, Dziwny Studio")
                } catch (e: Exception) { e.printStackTrace(); say("The video could not be saved.") }
            }.start()
        }

        @JavascriptInterface
        fun share(id: String, kind: String, title: String) {
            Thread {
                try {
                    val folder = File(cacheDir, "share").apply { deleteRecursively(); mkdirs() }
                    val copy = File(folder, fileName(title, kind))
                    video(id, kind).copyTo(copy)
                    val uri = FileProvider.getUriForFile(this@MainActivity, "com.fbmeylis.dziwnystudio.files", copy)
                    val send = Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    send.clipData = android.content.ClipData.newRawUri("", uri)
                    runOnUiThread { open(Intent.createChooser(send, title)) }
                } catch (e: Exception) { e.printStackTrace(); say("The video could not be shared.") }
            }.start()
        }

        private fun video(id: String, kind: String): File {
            require(id.matches(Regex("[0-9a-f]{10}")))
            return File(Studio.root, "Videos/$id/" + if (kind == "social") "social.mp4" else "video.mp4")
        }

        private fun fileName(title: String, kind: String): String =
            title.replace(Regex("[^\\p{L}\\p{N} ]"), "").trim().take(50).ifEmpty { "Dziwny" } + (if (kind == "social") " (social).mp4" else ".mp4")
    }

    companion object { @Volatile var visible = false }
}
