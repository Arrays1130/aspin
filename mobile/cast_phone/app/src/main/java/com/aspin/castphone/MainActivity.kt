package com.aspin.castphone

import android.Manifest
import android.annotation.SuppressLint
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.view.KeyEvent
import android.view.View
import android.view.WindowManager
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.aspin.castphone.databinding.ActivityMainBinding

class MainActivity : AppCompatActivity() {
    private lateinit var binding: ActivityMainBinding
    private val prefs by lazy { getSharedPreferences(PREFS, MODE_PRIVATE) }

    private val micPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (!granted) {
            Toast.makeText(this, R.string.mic_needed, Toast.LENGTH_LONG).show()
            openAppSettings()
        }
    }

    private val scanLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        if (result.resultCode != RESULT_OK) return@registerForActivityResult
        val url = result.data?.getStringExtra(ScanActivity.EXTRA_URL)
        if (!url.isNullOrBlank()) {
            connect(url, fromUserAttempt = true)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        setupWebView()
        binding.pasteBtn.setOnClickListener { pasteFromClipboard(manual = true) }
        binding.connectBtn.setOnClickListener { connectFromInput() }
        binding.scanBtn.setOnClickListener {
            scanLauncher.launch(Intent(this, ScanActivity::class.java))
        }
        binding.rePairFab.setOnClickListener { showPairing(clearSaved = true) }
        binding.retryBtn.setOnClickListener { retrySavedUrl() }
        binding.overlayRepairBtn.setOnClickListener { showPairing(clearSaved = true) }

        binding.urlInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                refreshConnectEnabled()
                binding.pairError.visibility = View.GONE
            }
        })

        ensureMicPermission()

        val fromIntent = extractPairUrl(intent)
        val saved = prefs.getString(KEY_URL, null)
        when {
            !fromIntent.isNullOrBlank() -> connect(fromIntent, fromUserAttempt = true)
            !saved.isNullOrBlank() -> connect(saved, fromUserAttempt = false)
            else -> showPairing(clearSaved = false)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        extractPairUrl(intent)?.let { connect(it, fromUserAttempt = true) }
    }

    /** Supports castphone://pair?url=https://192.168…/t/…/ */
    private fun extractPairUrl(intent: Intent?): String? {
        val data = intent?.data ?: return null
        if (data.scheme == "castphone" && data.host == "pair") {
            return data.getQueryParameter("url")
        }
        return data.toString().takeIf { it.startsWith("https://") }
    }

    private fun setupWebView() {
        val web = binding.webView
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            cacheMode = WebSettings.LOAD_DEFAULT
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        }
        web.webViewClient = LanSslWebViewClient(
            onSslBlocked = {
                runOnUiThread {
                    Toast.makeText(this, R.string.ssl_blocked, Toast.LENGTH_LONG).show()
                    showPairing(clearSaved = false)
                }
            },
            onPageOk = {
                runOnUiThread { hideUnreachable() }
            },
            onPageFailed = {
                runOnUiThread { showUnreachable() }
            },
            onAuthFailed = {
                runOnUiThread {
                    Toast.makeText(this, R.string.token_expired, Toast.LENGTH_LONG).show()
                    showPairing(clearSaved = true)
                }
            },
        )
        web.webChromeClient = object : WebChromeClient() {
            override fun onPermissionRequest(request: PermissionRequest?) {
                if (request == null) return
                val allowed = request.resources.filter {
                    it == PermissionRequest.RESOURCE_AUDIO_CAPTURE ||
                        it == PermissionRequest.RESOURCE_VIDEO_CAPTURE
                }.toTypedArray()
                if (allowed.isEmpty()) {
                    request.deny()
                } else {
                    request.grant(allowed)
                }
            }
        }
    }

    private fun connectFromInput() {
        connect(binding.urlInput.text?.toString().orEmpty(), fromUserAttempt = true)
    }

    private fun connect(raw: String, fromUserAttempt: Boolean) {
        val url = CastUrl.normalize(raw)
        if (url == null) {
            if (fromUserAttempt) {
                binding.pairError.visibility = View.VISIBLE
                binding.pairError.setText(R.string.invalid_url)
            }
            showPairing(clearSaved = false)
            return
        }
        prefs.edit().putString(KEY_URL, url).apply()
        binding.pairError.visibility = View.GONE
        binding.pairPanel.visibility = View.GONE
        binding.webView.visibility = View.VISIBLE
        binding.rePairFab.visibility = View.VISIBLE
        hideUnreachable()
        setKeepAwake(true)
        if (fromUserAttempt) {
            haptic()
            Toast.makeText(this, R.string.paired_ok, Toast.LENGTH_SHORT).show()
        }
        binding.webView.loadUrl(url)
    }

    private fun retrySavedUrl() {
        val saved = prefs.getString(KEY_URL, null)
        if (saved.isNullOrBlank()) {
            showPairing(clearSaved = false)
            return
        }
        hideUnreachable()
        binding.webView.loadUrl(saved)
    }

    private fun showPairing(clearSaved: Boolean) {
        if (clearSaved) {
            prefs.edit().remove(KEY_URL).apply()
            binding.webView.loadUrl("about:blank")
        }
        binding.webView.visibility = View.GONE
        binding.rePairFab.visibility = View.GONE
        hideUnreachable()
        setKeepAwake(false)
        binding.pairPanel.visibility = View.VISIBLE
        binding.pairError.visibility = View.GONE

        updateLastHostChip()

        val existing = prefs.getString(KEY_URL, null)
        if (!existing.isNullOrBlank() && binding.urlInput.text.isNullOrBlank()) {
            binding.urlInput.setText(existing)
        }
        if (binding.urlInput.text.isNullOrBlank()) {
            pasteFromClipboard(manual = false)
        }
        refreshConnectEnabled()
    }

    private fun updateLastHostChip() {
        val saved = prefs.getString(KEY_URL, null)
        val label = saved?.let { CastUrl.hostLabel(it) }
        if (label.isNullOrBlank()) {
            binding.lastHostChip.visibility = View.GONE
        } else {
            binding.lastHostChip.visibility = View.VISIBLE
            binding.lastHostChip.text = getString(R.string.last_paired, label)
        }
    }

    private fun refreshConnectEnabled() {
        val ok = CastUrl.normalize(binding.urlInput.text?.toString().orEmpty()) != null
        binding.connectBtn.isEnabled = ok
        binding.pairTip.setText(if (ok) R.string.pair_ready else R.string.pair_tip)
        binding.pairTip.setTextColor(
            ContextCompat.getColor(this, if (ok) R.color.cast_gold else R.color.cast_muted),
        )
    }

    private fun pasteFromClipboard(manual: Boolean) {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty().trim()
        if (text.isBlank()) return
        val normalized = CastUrl.normalize(text)
        if (normalized != null) {
            binding.urlInput.setText(normalized)
            if (!manual) {
                Toast.makeText(this, R.string.clipboard_url, Toast.LENGTH_SHORT).show()
            }
        } else if (manual) {
            binding.urlInput.setText(text)
        }
        refreshConnectEnabled()
    }

    private fun showUnreachable() {
        if (binding.webView.visibility == View.VISIBLE) {
            binding.unreachableOverlay.visibility = View.VISIBLE
        }
    }

    private fun hideUnreachable() {
        binding.unreachableOverlay.visibility = View.GONE
    }

    private fun setKeepAwake(on: Boolean) {
        if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun haptic() {
        try {
            if (Build.VERSION.SDK_INT >= 31) {
                val mgr = getSystemService(VibratorManager::class.java)
                mgr?.defaultVibrator?.vibrate(
                    VibrationEffect.createOneShot(40, VibrationEffect.DEFAULT_AMPLITUDE),
                )
            } else {
                @Suppress("DEPRECATION")
                val vibrator = getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
                if (Build.VERSION.SDK_INT >= 26) {
                    vibrator.vibrate(VibrationEffect.createOneShot(40, VibrationEffect.DEFAULT_AMPLITUDE))
                } else {
                    @Suppress("DEPRECATION")
                    vibrator.vibrate(40)
                }
            }
        } catch (_: Exception) {
        }
    }

    private fun ensureMicPermission() {
        val ok = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (!ok) {
            micPermission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun openAppSettings() {
        try {
            val intent = Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", packageName, null),
            )
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
        } catch (_: Exception) {
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN && binding.webView.visibility == View.VISIBLE) {
            binding.webView.evaluateJavascript(
                "(function(){var b=document.getElementById('stopBtn'); if(b) b.click();})();",
                null,
            )
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val web = binding.webView
        if (web.visibility == View.VISIBLE && web.canGoBack()) {
            web.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    companion object {
        private const val PREFS = "cast_phone"
        private const val KEY_URL = "paired_url"
    }
}
