package com.aspin.castphone

import android.net.Uri
import java.net.InetAddress

object CastUrl {
    private val privateV4 = Regex(
        """^(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})$""",
    )

    fun normalize(raw: String): String? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val withScheme = if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "https://$trimmed"
        }
        val uri = runCatching { Uri.parse(withScheme) }.getOrNull() ?: return null
        if (uri.scheme != "https") return null
        val host = uri.host?.trim().orEmpty()
        if (host.isEmpty() || !isPrivateLanHost(host)) return null
        val path = uri.path.orEmpty()
        if (!path.contains("/t/")) return null
        val port = if (uri.port != -1) ":${uri.port}" else ""
        val normalizedPath = if (path.endsWith("/")) path else "$path/"
        return "https://$host$port$normalizedPath"
    }

    fun isPrivateLanHost(host: String): Boolean {
        if (host.equals("localhost", ignoreCase = true) || host == "127.0.0.1") return true
        if (privateV4.matches(host)) return true
        return runCatching {
            val addr = InetAddress.getByName(host)
            addr.isSiteLocalAddress || addr.isLoopbackAddress
        }.getOrDefault(false)
    }

    /** Short host:port label for UI chips, e.g. 192.168.1.10:8765 */
    fun hostLabel(url: String): String? {
        val normalized = normalize(url) ?: return null
        val uri = Uri.parse(normalized)
        val host = uri.host ?: return null
        return if (uri.port != -1) "$host:${uri.port}" else host
    }
}
