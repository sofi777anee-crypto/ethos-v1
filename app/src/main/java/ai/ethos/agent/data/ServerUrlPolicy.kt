package ai.ethos.agent.data

import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * Validates and normalizes the Ethos server URL.
 *
 * Remote servers must use HTTPS because session cookies and credentials are
 * sent with every API request. Cleartext HTTP is only allowed for loopback
 * hosts (the on-device local runtime) and the Android emulator host alias.
 */
object ServerUrlPolicy {
    private val cleartextHosts = setOf("localhost", "127.0.0.1", "::1", "10.0.2.2")

    fun normalize(raw: String): String? {
        var value = raw.trim()
        if (value.isBlank()) return null
        val scheme = Regex("^([A-Za-z][A-Za-z0-9+.-]*)://").find(value)?.groupValues?.get(1)?.lowercase()
        if (scheme != null && scheme !in setOf("http", "https")) return null
        val lower = value.lowercase()
        value = when {
            lower.startsWith("https://") -> "https://" + value.substring(8)
            lower.startsWith("http://") -> "http://" + value.substring(7)
            else -> {
                val authority = value.substringBefore("/")
                val host = if (authority.startsWith("[")) {
                    authority.substringAfter("[").substringBefore("]").lowercase()
                } else {
                    authority.substringBefore(":").lowercase()
                }
                (if (host in cleartextHosts) "http://" else "https://") + value
            }
        }
        val parsed = value.toHttpUrlOrNull() ?: return null
        if (parsed.username.isNotEmpty() || parsed.password.isNotEmpty()) return null
        if (parsed.scheme == "http" && parsed.host.lowercase() !in cleartextHosts) return null
        return value.trimEnd('/')
    }
}
