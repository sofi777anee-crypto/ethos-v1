package ai.ethos.agent.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import ai.ethos.agent.data.EthosApi
import ai.ethos.agent.data.EthosApiException
import ai.ethos.agent.data.EthosSettings
import ai.ethos.agent.data.PersistentCookieJar
import ai.ethos.agent.data.arr
import ai.ethos.agent.data.bool
import ai.ethos.agent.data.int
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

enum class AppScreen {
    LOADING,
    SETUP,
    LOGIN,
    HOME,
    CHAT,
    PROFILE,
}

data class ChatMessage(
    val id: String,
    val role: String,
    val content: String,
    val streaming: Boolean = false,
)

data class TaskSummary(
    val sessionId: String,
    val title: String,
    val projectName: String = "",
    val starred: Boolean = false,
)

data class EthosUiState(
    val screen: AppScreen = AppScreen.LOADING,
    val serverMode: String = "remote",
    val remoteUrl: String = "",
    val loading: Boolean = false,
    val error: String? = null,
    val toast: String? = null,
    val authenticated: Boolean = false,
    val userName: String = "",
    val userEmail: String = "",
    val userId: String = "",
    val userPlan: String = "free",
    val tasks: List<TaskSummary> = emptyList(),
    val activeConversationId: String = "",
    val chatMessages: List<ChatMessage> = emptyList(),
    val isStreaming: Boolean = false,
    val statusText: String = "",
    val profileName: String = "",
    val profileEmail: String = "",
    val profileUserId: String = "",
    val avatarColor: String = "#0D7C66",
    val language: String = "English",
    val appearance: String = "light",
    val planLabel: String = "Self-Hosted",
    val tokensText: String = "0",
    val usage: JsonObject? = null,
    val usageOpen: Boolean = false,
)

class EthosViewModel(application: Application) : AndroidViewModel(application) {
    private val settings = EthosSettings(application)
    private val cookieJar = PersistentCookieJar(application)
    private val api = EthosApi(settings, cookieJar)

    private val _uiState = MutableStateFlow(
        EthosUiState(
            screen = if (settings.isConfigured()) AppScreen.LOADING else AppScreen.SETUP,
            serverMode = settings.serverMode,
            remoteUrl = settings.remoteUrl,
            userName = settings.userName,
            userEmail = settings.userEmail,
            userId = settings.userId,
            userPlan = settings.userPlan,
            language = settings.language,
            appearance = settings.appearance,
            profileName = settings.userName,
            profileEmail = settings.userEmail,
            profileUserId = settings.userId,
        ),
    )
    val uiState: StateFlow<EthosUiState> = _uiState.asStateFlow()

    private var streamJob: Job? = null
    private var activeRequestId: String? = null

    init {
        if (settings.isConfigured()) {
            viewModelScope.launch { bootstrap() }
        }
    }

    private fun normalizeUrl(raw: String): String? {
        var value = raw.trim()
        if (value.isBlank()) return null
        if (!value.startsWith("http://") && !value.startsWith("https://")) {
            val local = value.startsWith("localhost") || value.startsWith("127.0.0.1") ||
                value.startsWith("10.0.2.2") || value.startsWith("192.168.")
            value = (if (local) "http://" else "https://") + value
        }
        value = value.trimEnd('/')
        return if (value.toHttpUrlOrNull() != null) value else null
    }

    private suspend fun bootstrap() {
        _uiState.update { it.copy(screen = AppScreen.LOADING, loading = true, error = null) }
        if (!api.healthz()) {
            _uiState.update {
                it.copy(
                    screen = AppScreen.SETUP,
                    loading = false,
                    error = "Could not reach ${settings.baseUrl().ifBlank { "the server" }}. Check the address and that the server is running.",
                )
            }
            return
        }
        try {
            val auth = api.authMe()
            if (auth.bool("authenticated")) {
                applyAuth(auth)
                enterHomeAfterAuth()
            } else {
                _uiState.update { it.copy(screen = AppScreen.LOGIN, loading = false, authenticated = false, error = null) }
            }
        } catch (e: Exception) {
            _uiState.update {
                it.copy(
                    screen = AppScreen.SETUP,
                    loading = false,
                    error = e.message ?: "Could not connect to the server.",
                )
            }
        }
    }

    private fun applyAuth(auth: JsonObject) {
        val mode = auth.str("mode")
        val user = auth.obj("user")
        if (user != null) {
            val map = mapOf(
                "user_id" to user.str("user_id"),
                "email" to user.str("email"),
                "name" to user.str("name").ifBlank { user.str("email").substringBefore("@") },
                "plan" to user.str("plan").ifBlank { "free" },
            )
            settings.saveAccount(map)
            _uiState.update {
                it.copy(
                    authenticated = true,
                    userId = map["user_id"].orEmpty(),
                    userEmail = map["email"].orEmpty(),
                    userName = map["name"].orEmpty(),
                    userPlan = map["plan"].orEmpty(),
                    profileName = map["name"].orEmpty(),
                    profileEmail = map["email"].orEmpty(),
                    profileUserId = map["user_id"].orEmpty(),
                )
            }
        } else if (mode == "local_open") {
            _uiState.update {
                it.copy(
                    authenticated = true,
                    userName = settings.userName.ifBlank { "Local User" },
                    userEmail = settings.userEmail,
                    userId = settings.userId,
                    profileName = settings.userName.ifBlank { "Local User" },
                    profileEmail = settings.userEmail,
                    profileUserId = settings.userId,
                )
            }
        }
    }

    private suspend fun enterHomeAfterAuth() {
        val profile = runCatching { api.profileState() }.getOrNull()
        val sessions = runCatching { api.sessions() }.getOrNull()
        val usage = runCatching { api.usage() }.getOrNull()
        if (sessions != null) {
            val current = sessions.str("current_session_id").ifBlank { settings.conversationId() }
            if (current.isNotBlank()) settings.setConversationId(current)
        }
        applyProfile(profile, usage, sessions)
        _uiState.update {
            it.copy(
                screen = AppScreen.HOME,
                loading = false,
                authenticated = true,
                error = null,
                activeConversationId = settings.conversationId(),
            )
        }
    }

    private fun applyProfile(profile: JsonObject?, usage: JsonObject?, sessions: JsonObject?) {
        val prefs = profile?.obj("preferences")
        val name = prefs?.str("name").orEmpty().ifBlank {
            _uiState.value.profileName.ifBlank {
                settings.userName.ifBlank {
                    _uiState.value.userEmail.ifBlank { settings.userEmail }.substringBefore("@").ifBlank { "Account" }
                }
            }
        }
        val email = prefs?.str("email").orEmpty().ifBlank {
            _uiState.value.profileEmail.ifBlank { settings.userEmail }
        }
        val userId = prefs?.str("user_id").orEmpty().ifBlank {
            _uiState.value.profileUserId.ifBlank { settings.userId }
        }
        val avatar = prefs?.str("avatar_color").orEmpty().ifBlank { "#0D7C66" }
        val language = prefs?.str("language").orEmpty().ifBlank { settings.language }
        val appearance = prefs?.str("appearance").orEmpty().ifBlank { settings.appearance }
        settings.language = language
        settings.appearance = appearance

        val tasks = parseTasks(sessions)
        val usageSummary = usage?.let { formatTokens(it) } ?: _uiState.value.tokensText

        _uiState.update {
            it.copy(
                userName = name,
                profileName = name,
                userEmail = email,
                profileEmail = email,
                userId = userId,
                profileUserId = userId,
                avatarColor = avatar,
                language = language,
                appearance = appearance,
                tasks = if (sessions != null) tasks else it.tasks,
                tokensText = usageSummary,
                usage = usage ?: it.usage,
            )
        }
    }

    private fun formatTokens(usage: JsonObject): String {
        val tokens = (usage["total_tokens"] as? JsonPrimitive)?.contentOrNull?.toLongOrNull()
            ?: (usage.int("actual_input_tokens") + usage.int("actual_output_tokens")).toLong()
        val cost = (usage["estimated_cost_usd"] as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull() ?: 0.0
        return if (tokens > 0) String.format("%,d ($%.4f)", tokens, cost).replace(',', ',') else "0"
    }

    private fun parseTasks(sessions: JsonObject?): List<TaskSummary> {
        val arr = sessions?.arr("sessions") ?: return _uiState.value.tasks
        val out = ArrayList<TaskSummary>()
        for (el in arr) {
            val item = el as? JsonObject ?: continue
            val sid = item.str("session_id").ifBlank { item.str("id") }
            if (sid.isBlank()) continue
            val title = item.str("title").ifBlank { "Task $sid" }
            out.add(
                TaskSummary(
                    sessionId = sid,
                    title = title,
                    projectName = item.str("project_name"),
                    starred = item.bool("starred"),
                ),
            )
        }
        return out
    }

    fun configureRemote(rawUrl: String) {
        val normalized = normalizeUrl(rawUrl)
        if (normalized == null) {
            _uiState.update { it.copy(error = "Enter a valid server URL, for example https://your-server.example.com") }
            return
        }
        settings.serverMode = "remote"
        settings.remoteUrl = normalized
        _uiState.update {
            it.copy(
                serverMode = "remote",
                remoteUrl = normalized,
                loading = true,
                error = null,
                screen = AppScreen.LOADING,
            )
        }
        viewModelScope.launch {
            if (!api.healthz()) {
                _uiState.update {
                    it.copy(
                        screen = AppScreen.SETUP,
                        loading = false,
                        error = "Could not reach $normalized/healthz. Check the server or your connection.",
                    )
                }
                return@launch
            }
            try {
                val auth = api.authMe()
                if (auth.bool("authenticated")) {
                    applyAuth(auth)
                    enterHomeAfterAuth()
                } else {
                    _uiState.update { it.copy(screen = AppScreen.LOGIN, loading = false, error = null) }
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(screen = AppScreen.SETUP, loading = false, error = e.message ?: "Connection failed") }
            }
        }
    }

    fun showSetup() {
        _uiState.update { it.copy(screen = AppScreen.SETUP, error = null, toast = null) }
    }

    fun showLocalNotReady() {
        _uiState.update {
            it.copy(toast = "Local runtime (Python + PRoot) is not bundled yet — this is the next milestone. Use a remote server for now.")
        }
    }

    fun login(email: String, password: String, register: Boolean) {
        val cleanEmail = email.trim()
        if (cleanEmail.isBlank() || password.isBlank()) {
            _uiState.update { it.copy(error = "Email and password are required.", screen = AppScreen.LOGIN) }
            return
        }
        if (password.length < 6) {
            _uiState.update { it.copy(error = "Password must be at least 6 characters.", screen = AppScreen.LOGIN) }
            return
        }
        _uiState.update { it.copy(loading = true, error = null, screen = AppScreen.LOGIN) }
        viewModelScope.launch {
            try {
                val account = if (register) api.register(cleanEmail, password) else api.login(cleanEmail, password)
                val map = mapOf(
                    "user_id" to account.str("user_id"),
                    "email" to account.str("email").ifBlank { cleanEmail },
                    "name" to account.str("name").ifBlank { cleanEmail.substringBefore("@") },
                    "plan" to account.str("plan").ifBlank { "free" },
                )
                settings.saveAccount(map)
                settings.clearConversation()
                _uiState.update {
                    it.copy(
                        authenticated = true,
                        userId = map["user_id"].orEmpty(),
                        userEmail = map["email"].orEmpty(),
                        userName = map["name"].orEmpty(),
                        userPlan = map["plan"].orEmpty(),
                        profileName = map["name"].orEmpty(),
                        profileEmail = map["email"].orEmpty(),
                        profileUserId = map["user_id"].orEmpty(),
                    )
                }
                enterHomeAfterAuth()
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        loading = false,
                        error = e.message ?: "Authentication failed.",
                        screen = AppScreen.LOGIN,
                    )
                }
            }
        }
    }

    fun logout() {
        viewModelScope.launch(Dispatchers.IO) {
            runCatching { api.logout() }
            cookieJar.clear()
            settings.clearSession()
            _uiState.update {
                it.copy(
                    screen = AppScreen.LOGIN,
                    loading = false,
                    authenticated = false,
                    userName = "",
                    userEmail = "",
                    userId = "",
                    userPlan = "free",
                    profileName = "",
                    profileEmail = "",
                    profileUserId = "",
                    avatarColor = "#0D7C66",
                    tasks = emptyList(),
                    activeConversationId = "",
                    chatMessages = emptyList(),
                    isStreaming = false,
                    statusText = "",
                    usage = null,
                    tokensText = "0",
                    error = null,
                    toast = "Logged out",
                )
            }
        }
    }

    fun openProfile() {
        _uiState.update { it.copy(screen = AppScreen.PROFILE, error = null) }
        viewModelScope.launch {
            val profile = runCatching { api.profileState() }.getOrNull()
            val usage = runCatching { api.usage() }.getOrNull()
            applyProfile(profile, usage, null)
        }
    }

    fun closeProfile() {
        _uiState.update { it.copy(screen = AppScreen.HOME) }
        refreshHome()
    }

    fun refreshHome() {
        viewModelScope.launch {
            val profile = runCatching { api.profileState() }.getOrNull()
            val sessions = runCatching { api.sessions() }.getOrNull()
            val usage = runCatching { api.usage() }.getOrNull()
            if (sessions != null) {
                val current = sessions.str("current_session_id")
                if (current.isNotBlank() && settings.conversationId().isBlank()) settings.setConversationId(current)
            }
            applyProfile(profile, usage, sessions)
            _uiState.update { it.copy(activeConversationId = settings.conversationId()) }
        }
    }

    fun openTask(task: TaskSummary) {
        viewModelScope.launch {
            _uiState.update { it.copy(loading = true, error = null) }
            try {
                if (task.sessionId != _uiState.value.activeConversationId) {
                    api.switchSession(task.sessionId)
                    settings.setConversationId(task.sessionId)
                }
                val history = api.history()
                val sid = history.str("session_id").ifBlank { task.sessionId }
                if (sid.isNotBlank()) settings.setConversationId(sid)
                val messages = parseMessages(history)
                _uiState.update {
                    it.copy(
                        screen = AppScreen.CHAT,
                        activeConversationId = sid,
                        chatMessages = messages,
                        loading = false,
                        isStreaming = false,
                        statusText = "",
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(loading = false, toast = e.message ?: "Could not open task") }
            }
        }
    }

    fun createNewTask() {
        viewModelScope.launch {
            _uiState.update { it.copy(loading = true, error = null) }
            try {
                val res = api.newSession()
                val sid = res.str("session_id")
                if (sid.isNotBlank()) settings.setConversationId(sid)
                _uiState.update {
                    it.copy(
                        screen = AppScreen.CHAT,
                        activeConversationId = sid,
                        chatMessages = emptyList(),
                        loading = false,
                        isStreaming = false,
                        statusText = "",
                        usage = null,
                        tokensText = "0",
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(loading = false, toast = e.message ?: "Could not create task") }
            }
        }
    }

    private fun parseMessages(history: JsonObject): List<ChatMessage> {
        val arr = history.arr("messages") ?: return emptyList()
        val out = ArrayList<ChatMessage>(arr.size)
        for (el in arr) {
            val item = el as? JsonObject ?: continue
            val role = item.str("role").ifBlank { "assistant" }
            val content = item.str("content")
            if (content.isBlank()) continue
            out.add(ChatMessage(UUID.randomUUID().toString(), role, content))
        }
        return out
    }

    fun goHomeFromChat() {
        if (_uiState.value.isStreaming) stopStreaming()
        _uiState.update { it.copy(screen = AppScreen.HOME) }
        refreshHome()
    }

    fun sendMessage(text: String) {
        val message = text.trim()
        if (message.isBlank() || _uiState.value.isStreaming) return
        val requestId = UUID.randomUUID().toString()
        activeRequestId = requestId
        val userId = "user-${UUID.randomUUID()}"
        val assistantId = "assistant-$requestId"

        _uiState.update { state ->
            state.copy(
                chatMessages = state.chatMessages + listOf(
                    ChatMessage(userId, "user", message),
                    ChatMessage(assistantId, "assistant", "", streaming = true),
                ),
                isStreaming = true,
                statusText = "Thinking",
                error = null,
            )
        }

        streamJob = viewModelScope.launch(Dispatchers.IO) {
            try {
                api.streamChat(message, requestId) { event -> handleStreamEvent(event, assistantId) }
                val state = _uiState.value
                if (state.isStreaming && activeRequestId == requestId) {
                    _uiState.update { s ->
                        s.copy(
                            chatMessages = s.chatMessages.map {
                                if (it.id == assistantId && it.streaming) {
                                    it.copy(
                                        content = it.content.ifBlank { "The response stream ended before the model replied. Please try again." },
                                        streaming = false,
                                    )
                                } else it
                            },
                            isStreaming = false,
                            statusText = "",
                        )
                    }
                }
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                if (activeRequestId == requestId) {
                    _uiState.update { s ->
                        s.copy(
                            chatMessages = s.chatMessages.map {
                                if (it.id == assistantId) {
                                    it.copy(
                                        content = if (it.content.isBlank()) "Request failed: ${e.message ?: "Unknown error"}" else it.content,
                                        streaming = false,
                                    )
                                } else it
                            },
                            isStreaming = false,
                            statusText = "",
                        )
                    }
                }
            } finally {
                if (activeRequestId == requestId) activeRequestId = null
            }
        }
    }

    private fun handleStreamEvent(event: JsonObject, assistantId: String) {
        val status = event.str("status")
        val toolProgress = event.str("tool_progress")
        val toolStep = event.obj("tool_step")
        val toolResult = event.obj("tool_result")
        val sessionTitle = event.str("session_title")
        val cancelled = event.bool("cancelled")
        val done = event.bool("done")
        val error = if ("error" in event) event.str("error") else ""
        val reset = event.bool("draft_reset") || event.bool("stream_reset")
        val token = event.str("draft_token").ifBlank { event.str("token") }
        val reply = event.str("reply").ifBlank { event.str("text").ifBlank { event.str("content") } }

        _uiState.update { state ->
            var messages = state.chatMessages
            var streaming = state.isStreaming
            var statusText = state.statusText
            var tasks = state.tasks

            if (sessionTitle.isNotBlank()) {
                tasks = tasks.map { if (it.sessionId == state.activeConversationId) it.copy(title = sessionTitle) else it }
            }
            if (status.isNotBlank()) statusText = status
            if (toolProgress.isNotBlank()) statusText = toolProgress
            if (toolStep != null) statusText = "Running ${toolStep.str("name")}"
            if (toolResult != null) statusText = "Completed ${toolResult.str("name")}"

            if (reset) {
                messages = messages.map { if (it.id == assistantId) it.copy(content = "") else it }
            }
            if (token.isNotBlank()) {
                messages = messages.map { if (it.id == assistantId) it.copy(content = it.content + token) else it }
            }
            if (cancelled) {
                messages = messages.map {
                    if (it.id == assistantId) it.copy(content = "تم إيقاف المهمة.", streaming = false) else it
                }
                streaming = false
                statusText = "Stopped"
            } else if (error.isNotBlank()) {
                messages = messages.map {
                    if (it.id == assistantId) it.copy(content = "Request failed: $error", streaming = false) else it
                }
                streaming = false
                statusText = "Failed"
            } else if (done) {
                messages = messages.map {
                    if (it.id == assistantId) {
                        it.copy(
                            content = reply.ifBlank { it.content },
                            streaming = false,
                        )
                    } else it
                }
                streaming = false
                statusText = "Completed"
            }

            state.copy(
                chatMessages = messages,
                isStreaming = streaming,
                statusText = statusText,
                tasks = tasks,
            )
        }
    }

    fun stopStreaming() {
        val requestId = activeRequestId ?: return
        activeRequestId = null
        streamJob?.cancel()
        streamJob = null
        viewModelScope.launch(Dispatchers.IO) { api.cancelChat(requestId) }
        _uiState.update { state ->
            state.copy(
                chatMessages = state.chatMessages.map {
                    if (it.streaming) {
                        it.copy(content = it.content.ifBlank { "تم إيقاف المهمة." }, streaming = false)
                    } else it
                },
                isStreaming = false,
                statusText = "Stopped",
            )
        }
    }

    fun openUsage() {
        _uiState.update { it.copy(usageOpen = true) }
        viewModelScope.launch {
            val usage = runCatching { api.usage() }.getOrNull()
            if (usage != null) {
                _uiState.update { it.copy(usage = usage, tokensText = formatTokens(usage)) }
            }
        }
    }

    fun closeUsage() {
        _uiState.update { it.copy(usageOpen = false) }
    }

    fun rateTask(stars: Int) {
        viewModelScope.launch {
            try {
                api.rate(stars)
                val usage = runCatching { api.usage() }.getOrNull()
                _uiState.update {
                    it.copy(usage = usage ?: it.usage, toast = "Rated $stars/5")
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(toast = e.message ?: "Could not save rating") }
            }
        }
    }

    fun updateAppearance(appearance: String) {
        settings.appearance = appearance
        _uiState.update { it.copy(appearance = appearance) }
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                api.updateProfileState(
                    buildJsonObject {
                        put(
                            "preferences",
                            buildJsonObject {
                                put("appearance", appearance)
                            },
                        )
                    },
                )
            }
        }
    }

    fun updateLanguage(language: String) {
        settings.language = language
        _uiState.update { it.copy(language = language) }
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                api.updateProfileState(
                    buildJsonObject {
                        put(
                            "preferences",
                            buildJsonObject {
                                put("language", language)
                            },
                        )
                    },
                )
            }
        }
    }

    fun cycleLanguage() {
        val current = _uiState.value.language
        val arabic = current == "العربية" || current == "Arabic" || current == "ar"
        val next = if (arabic) "English" else "العربية"
        updateLanguage(next)
        showToast("Language saved: $next")
    }

    fun cycleAppearance() {
        val next = when (_uiState.value.appearance) {
            "light" -> "dark"
            "dark" -> "system"
            else -> "light"
        }
        updateAppearance(next)
        val label = when (next) {
            "dark" -> "Dark mode"
            "system" -> "Follow system"
            else -> "Light mode"
        }
        showToast("Appearance: $label")
    }

    fun showToast(message: String) {
        _uiState.update { it.copy(toast = message) }
    }

    fun consumeToast() {
        _uiState.update { it.copy(toast = null) }
    }

    fun clearError() {
        _uiState.update { it.copy(error = null) }
    }

    override fun onCleared() {
        super.onCleared()
        streamJob?.cancel()
    }
}
