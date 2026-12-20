package ai.ethos.agent.data

import android.content.Context

class EthosSettings(context: Context) {
    private val prefs = context.getSharedPreferences("ethos_settings", Context.MODE_PRIVATE)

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

    var appearance: String
        get() = prefs.getString("appearance", "light") ?: "light"
        set(value) = prefs.edit().putString("appearance", value).apply()

    fun baseUrl(): String = when (serverMode) {
        "local" -> "http://127.0.0.1:$localPort"
        else -> remoteUrl.trim().trimEnd('/')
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
