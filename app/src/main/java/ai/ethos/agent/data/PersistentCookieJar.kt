package ai.ethos.agent.data

import android.content.Context
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import org.json.JSONArray
import org.json.JSONObject

/**
 * Small persistent cookie jar for the Ethos session cookie.
 * Cookies live in app-private SharedPreferences and never leave the device.
 */
class PersistentCookieJar(context: Context) : CookieJar {
    private val prefs = context.getSharedPreferences("ethos_cookies", Context.MODE_PRIVATE)

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        if (cookies.isEmpty()) return
        val now = System.currentTimeMillis()
        val current = load().filter { it.expiresAt > now }.toMutableList()
        for (cookie in cookies) {
            current.removeAll {
                it.name == cookie.name && it.domain == cookie.domain && it.path == cookie.path
            }
            if (cookie.expiresAt > now) current.add(cookie)
        }
        persist(current)
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val now = System.currentTimeMillis()
        val all = load()
        val valid = all.filter { it.expiresAt > now }
        if (valid.size != all.size) persist(valid)
        return valid.filter { it.matches(url) }
    }

    fun clear() {
        prefs.edit().remove("cookies").apply()
    }

    private fun load(): List<Cookie> {
        val raw = prefs.getString("cookies", "") ?: ""
        if (raw.isBlank()) return emptyList()
        return runCatching {
            val arr = JSONArray(raw)
            val out = ArrayList<Cookie>(arr.length())
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val builder = Cookie.Builder()
                    .name(o.optString("name"))
                    .value(o.optString("value"))
                    .path(o.optString("path", "/"))
                val domain = o.optString("domain")
                if (o.optBoolean("hostOnly", true)) builder.hostOnlyDomain(domain)
                else builder.domain(domain)
                val expiresAt = o.optLong("expiresAt", Long.MAX_VALUE)
                if (expiresAt != Long.MAX_VALUE) builder.expiresAt(expiresAt)
                if (o.optBoolean("secure", false)) builder.secure()
                if (o.optBoolean("httpOnly", false)) builder.httpOnly()
                out.add(builder.build())
            }
            out
        }.getOrDefault(emptyList())
    }

    private fun persist(cookies: List<Cookie>) {
        val arr = JSONArray()
        for (c in cookies) {
            val o = JSONObject()
            o.put("name", c.name)
            o.put("value", c.value)
            o.put("domain", c.domain)
            o.put("path", c.path)
            o.put("expiresAt", c.expiresAt)
            o.put("secure", c.secure)
            o.put("httpOnly", c.httpOnly)
            o.put("hostOnly", c.hostOnly)
            arr.put(o)
        }
        prefs.edit().putString("cookies", arr.toString()).apply()
    }
}
