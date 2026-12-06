package com.aspin.castphone

import android.graphics.Bitmap
import android.net.http.SslError
import android.webkit.SslErrorHandler
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import java.net.URI

/**
 * Trust CAST's self-signed LAN cert only for private hosts — no public HTTPS bypass.
 */
class LanSslWebViewClient(
    private val onSslBlocked: () -> Unit = {},
    private val onPageOk: () -> Unit = {},
    private val onPageFailed: () -> Unit = {},
    private val onAuthFailed: () -> Unit = {},
) : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
        val url = request.url?.toString().orEmpty()
        return !isAllowedCastUrl(url)
    }

    override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
        super.onPageStarted(view, url, favicon)
    }

    override fun onPageFinished(view: WebView?, url: String?) {
        super.onPageFinished(view, url)
        if (!url.isNullOrBlank() && url != "about:blank" && isAllowedCastUrl(url)) {
            onPageOk()
        }
    }

    override fun onReceivedError(
        view: WebView,
        request: WebResourceRequest,
        error: WebResourceError,
    ) {
        if (request.isForMainFrame) {
            onPageFailed()
        }
    }

    override fun onReceivedHttpError(
        view: WebView,
        request: WebResourceRequest,
        errorResponse: WebResourceResponse,
    ) {
        if (!request.isForMainFrame) return
        if (errorResponse.statusCode == 401) {
            onAuthFailed()
            return
        }
        if (errorResponse.statusCode >= 400) {
            onPageFailed()
        }
    }

    override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
        val url = error.url.orEmpty()
        if (isAllowedCastUrl(url)) {
            handler.proceed()
        } else {
            handler.cancel()
            onSslBlocked()
        }
    }

    private fun isAllowedCastUrl(url: String): Boolean {
        val uri = runCatching { URI(url) }.getOrNull() ?: return false
        if (uri.scheme != "https") return false
        val host = uri.host ?: return false
        return CastUrl.isPrivateLanHost(host)
    }
}
