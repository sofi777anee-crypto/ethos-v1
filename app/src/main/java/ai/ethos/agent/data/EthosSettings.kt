package ai.ethos.agent.data

import android.content.Context

class EthosSettings(context: Context) {
    private val prefs = context.getSharedPreferences("ethos_settings", Context.MODE_PRIVATE)

    init {
        // Older builds stored the selected value without an explicitness flag.
        // A stored value was always a deliberate choice or an adopted server
        // value, so migrate it to explicit once instead of guessing from the
        // value itself (which lost explicit "light"/"English" selections).
        val editor = prefs.edit()
        var migrated = false
        if (prefs.contains("language") && !prefs.contains("language_explicit")) {
            editor.putBoolean("language_explicit", true)
            migrated = true
        }
        if (prefs.contains("appearance") && !prefs.contains("appearance_explicit")) {
            editor.putBoolean("appearance_explicit", true)
            migrated = true
        }
        if (migrated) editor.commit()
    }

    var serverMode: String
        get() = prefs.getString("server_mode", "remote") ?: "remote"
        set(value) = prefs.edit().putString("server_mode", value).apply()

    var remoteUrl: String
        get() = prefs.getString("remote_url", "") ?: ""
        set(value) = prefs.edit().putString("remote_url", value.trim().trimEnd('/')).apply()

    var localPort: Int
        get() = prefs.getInt("local_port", 18180)
        set(value) = prefs.edit().putInt("local_port", value).apply()

    var localProvider: String
        get() = prefs.getString("local_provider", "gemini") ?: "gemini"
        set(value) = prefs.edit().putString("local_provider", value).apply()

    var localModel: String
        get() = prefs.getString("local_model", "gemini-2.5-flash") ?: "gemini-2.5-flash"
        set(value) = prefs.edit().putString("local_model", value).apply()

    var userId: String
        get() = prefs.getString("user_id", "") ?: ""
        set(value) = prefs.edit().putString("user_id", value).apply()

    var userEmail: String
        get() = prefs.getString("user_email", "") ?: ""
        set(value) = prefs.edit().putString("user_email", value).apply()

    var userName: String
        get() = prefs.getString("user_name", "") ?: ""
        set(value) = prefs.edit().putString("user_name", value).apply()

    var userPlan: String
        get() = prefs.getString("user_plan", "free") ?: "free"
        set(value) = prefs.edit().putString("user_plan", value).apply()

    var language: String
        get() = prefs.getString("language", "English") ?: "English"
        set(value) = prefs.edit().putString("language", value).apply()

    var languageExplicit: Boolean
        get() = if (prefs.contains("language_explicit")) {
            prefs.getBoolean("language_explicit", false)
        } else {
            prefs.contains("language")
        }
        set(value) = prefs.edit().putBoolean("language_explicit", value).apply()

    var languageSyncPending: Boolean
        get() = prefs.getBoolean("language_sync_pending", false)
        set(value) = prefs.edit().putBoolean("language_sync_pending", value).apply()

    var appearance: String
        get() = prefs.getString("appearance", "light") ?: "light"
        set(value) = prefs.edit().putString("appearance", value).apply()

    var appearanceExplicit: Boolean
        get() = if (prefs.contains("appearance_explicit")) {
            prefs.getBoolean("appearance_explicit", false)
        } else {
            prefs.contains("appearance")
        }
        set(value) = prefs.edit().putBoolean("appearance_explicit", value).apply()

    var appearanceSyncPending: Boolean
        get() = prefs.getBoolean("appearance_sync_pending", false)
        set(value) = prefs.edit().putBoolean("appearance_sync_pending", value).apply()

    fun saveLanguageSelection(value: String) {
        // commit() keeps the selected UI language durable even if the process dies right after the tap.
        prefs.edit()
            .putString("language", value)
            .putBoolean("language_explicit", true)
            .putBoolean("language_sync_pending", true)
            .commit()
    }

    fun adoptLanguageFromServer(value: String) {
        prefs.edit()
            .putString("language", value)
            .putBoolean("language_explicit", false)
            .commit()
    }

    fun markLanguageSynced(value: String) {
        if (language == value) prefs.edit().putBoolean("language_sync_pending", false).commit()
    }

    fun markLanguageSyncPending() {
        prefs.edit().putBoolean("language_sync_pending", true).commit()
    }

    fun saveAppearanceSelection(value: String) {
        prefs.edit()
            .putString("appearance", value)
            .putBoolean("appearance_explicit", true)
            .putBoolean("appearance_sync_pending", true)
            .commit()
    }

    fun adoptAppearanceFromServer(value: String) {
        prefs.edit()
            .putString("appearance", value)
            .putBoolean("appearance_explicit", false)
            .commit()
    }

    fun markAppearanceSynced(value: String) {
        if (appearance == value) prefs.edit().putBoolean("appearance_sync_pending", false).commit()
    }

    fun markAppearanceSyncPending() {
        prefs.edit().putBoolean("appearance_sync_pending", true).commit()
    }

    fun baseUrl(): String = when (serverMode) {
        "local" -> "http://127.0.0.1:$localPort"
        // Re-validate stored values: older builds allowed cleartext remote URLs.
        else -> ServerUrlPolicy.normalize(remoteUrl).orEmpty()
    }

    fun isConfigured(): Boolean = baseUrl().isNotBlank()

    private fun identityKey(): String = userId.ifBlank { "local" }

    fun conversationId(): String =
        prefs.getString("conversation_${identityKey()}", "") ?: ""

    fun setConversationId(sessionId: String) {
        if (sessionId.isBlank()) return
        prefs.edit().putString("conversation_${identityKey()}", sessionId).apply()
    }

    fun clearConversation() {
        prefs.edit().remove("conversation_${identityKey()}").apply()
    }

    fun saveAccount(user: Map<String, String>) {
        prefs.edit()
            .putString("user_id", user["user_id"] ?: "")
            .putString("user_email", user["email"] ?: "")
            .putString("user_name", user["name"] ?: (user["email"]?.substringBefore("@") ?: ""))
            .putString("user_plan", user["plan"] ?: "free")
            .apply()
    }

    fun clearSession() {
        prefs.edit()
            .remove("user_id")
            .remove("user_email")
            .remove("user_name")
            .remove("user_plan")
            .remove("conversation_${identityKey()}")
            .apply()
    }
}
