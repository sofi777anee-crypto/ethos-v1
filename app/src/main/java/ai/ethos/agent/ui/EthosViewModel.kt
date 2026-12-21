package ai.ethos.agent.ui

import android.app.Application
import android.content.Intent
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.core.content.ContextCompat
import ai.ethos.agent.data.LocalApiKeyStore
import ai.ethos.agent.data.EthosApi
import ai.ethos.agent.data.EthosApiException
import ai.ethos.agent.data.EthosSettings
import ai.ethos.agent.data.PersistentCookieJar
import ai.ethos.agent.data.arr
import ai.ethos.agent.data.bool
import ai.ethos.agent.data.int
import ai.ethos.agent.data.long
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import ai.ethos.agent.runtime.LocalRuntimePhase
import ai.ethos.agent.runtime.LocalRuntimeService
import ai.ethos.agent.runtime.LocalRuntimeState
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
    FILES,
}

data class ChatMessage(
    val id: String,
    val role: String,
    val content: String,
    val streaming: Boolean = false,
)

data class ChatExecutionStep(
    val callId: String,
    val tool: String,
    val label: String,
    val state: String = "running",
    val preview: String = "",
)

data class ChatLivePreview(
    val tab: String = "workspace",
    val title: String = "",
    val status: String = "working",
    val command: String = "",
    val path: String = "",
    val url: String = "",
    val text: String = "",
    val content: String = "",
    val output: String = "",
)

data class TaskSummary(
    val sessionId: String,
    val title: String,
    val projectName: String = "",
    val starred: Boolean = false,
)

data class WorkspaceFile(
    val name: String,
    val size: Long,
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
    val executionIntro: String = "",
    val executionDraft: String = "",
    val executionSteps: List<ChatExecutionStep> = emptyList(),
    val livePreview: ChatLivePreview? = null,
    val chatArtifacts: List<JsonObject> = emptyList(),
    val isStreaming: Boolean = false,
    val statusText: String = "",
    val modelLabel: String = "Ethos Lite",
    val discoveredModels: List<String> = emptyList(),
    val discoveringModels: Boolean = false,
    val modelDiscoveryError: String? = null,
    val sessionMeta: JsonObject? = null,
    val composerDraft: String = "",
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
    val profileState: JsonObject? = null,
    val profileSubpage: String = "",
    val subLoading: Boolean = false,
    val subError: String? = null,
    val skills: List<JsonObject> = emptyList(),
    val connectors: List<JsonObject> = emptyList(),
    val dataControls: JsonObject? = null,
    val evalData: JsonObject? = null,
    val walletData: JsonObject? = null,
    val browserData: JsonObject? = null,
    val cronJobs: List<JsonObject> = emptyList(),
    val projects: List<JsonObject> = emptyList(),
    val files: List<WorkspaceFile> = emptyList(),
    val editingFile: String = "",
    val editorContent: String = "",
    val editorLoading: Boolean = false,
    val localRuntimePhase: LocalRuntimePhase = LocalRuntimePhase.STOPPED,
    val localRuntimeMessage: String = "",
    val localRuntimeProgress: Int = 0,
    val localProvider: String = "gemini",
    val localModel: String = "gemini-2.5-flash",
    val localError: String? = null,
)

class EthosViewModel(application: Application) : AndroidViewModel(application) {
    private val settings = EthosSettings(application)
    private val localApiKeyStore = LocalApiKeyStore(application)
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
            localProvider = settings.localProvider,
            localModel = settings.localModel,
            localRuntimePhase = LocalRuntimeState.value.value.phase,
            localRuntimeMessage = LocalRuntimeState.value.value.message,
            localRuntimeProgress = LocalRuntimeState.value.value.progress,
        ),
    )
    val uiState: StateFlow<EthosUiState> = _uiState.asStateFlow()

    private var streamJob: Job? = null
    private var activeRequestId: String? = null

    init {
        viewModelScope.launch {
            LocalRuntimeState.value.collect { runtime ->
                _uiState.update {
                    it.copy(
                        localRuntimePhase = runtime.phase,
                        localRuntimeMessage = runtime.message,
                        localRuntimeProgress = runtime.progress,
                        localError = if (runtime.phase == LocalRuntimePhase.FAILED) runtime.message else it.localError,
                        loading = if (runtime.phase == LocalRuntimePhase.FAILED && it.serverMode == "local") false else it.loading,
                        screen = if (runtime.phase == LocalRuntimePhase.FAILED && it.serverMode == "local") AppScreen.SETUP else it.screen,
                    )
                }
                if (runtime.phase == LocalRuntimePhase.RUNNING && _uiState.value.serverMode == "local") {
                    connectLocalWhenReady()
                }
            }
        }
        if (settings.isConfigured()) {
            viewModelScope.launch { bootstrap() }
        }
    }

    private var localConnectJob: Job? = null

    private fun connectLocalWhenReady() {
        if (localConnectJob?.isActive == true) return
        localConnectJob = viewModelScope.launch {
            repeat(40) {
                if (api.healthz()) {
                    try {
                        val auth = api.authMe()
                        if (auth.bool("authenticated") || auth.str("mode") == "local_open") applyAuth(auth)
                        enterHomeAfterAuth()
                    } catch (error: Exception) {
                        _uiState.update { it.copy(screen = AppScreen.SETUP, loading = false, error = error.message ?: "Local server connection failed") }
                    }
                    return@launch
                }
                kotlinx.coroutines.delay(500)
            }
            _uiState.update { it.copy(screen = AppScreen.SETUP, loading = false, error = "Local server started but did not answer on port ${settings.localPort}.") }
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
        val model = runCatching { api.modelSettings() }.getOrNull()
        val modelName = model?.str("model").orEmpty()
        val modelLabel = when (modelName) {
            "gemini-2.5-pro" -> "Ethos Max"
            "gemini-2.5-flash" -> if (model?.bool("enable_reflection") == true) "Ethos Standard" else "Ethos Lite"
            "" -> _uiState.value.modelLabel
            else -> modelName
        }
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
                modelLabel = modelLabel,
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
                profileState = profile ?: it.profileState,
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
        if (settings.serverMode == "local") stopLocalRuntimeService()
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

    fun startLocalRuntime(provider: String, model: String, apiKey: String) {
        val selectedProvider = provider.trim().lowercase().ifBlank { "gemini" }
        if (selectedProvider !in setOf("gemini", "openai")) {
            _uiState.update { it.copy(localError = "Choose Gemini or OpenAI for the local server.") }
            return
        }
        val selectedModel = model.trim().ifBlank { if (selectedProvider == "openai") "gpt-4.1-mini" else "gemini-2.5-flash" }
        val secret = apiKey.trim().ifBlank { localApiKeyStore.read(selectedProvider) }
        if (secret.isBlank()) {
            _uiState.update { it.copy(localError = "Enter your $selectedProvider API key to start the local server.") }
            return
        }
        settings.localProvider = selectedProvider
        settings.localModel = selectedModel
        localApiKeyStore.save(selectedProvider, secret)
        settings.serverMode = "local"
        settings.localPort = 18180
        _uiState.update {
            it.copy(
                serverMode = "local",
                localProvider = selectedProvider,
                localModel = selectedModel,
                screen = AppScreen.SETUP,
                loading = false,
                error = null,
                localError = null,
            )
        }
        val intent = Intent(getApplication<Application>(), LocalRuntimeService::class.java).apply {
            action = LocalRuntimeService.ACTION_START
            putExtra(LocalRuntimeService.EXTRA_PROVIDER, selectedProvider)
            putExtra(LocalRuntimeService.EXTRA_MODEL, selectedModel)
            putExtra(LocalRuntimeService.EXTRA_API_KEY, secret)
        }
        runCatching { ContextCompat.startForegroundService(getApplication(), intent) }
            .onFailure { error ->
                _uiState.update { it.copy(screen = AppScreen.SETUP, loading = false, localError = error.message ?: "Could not start local service") }
            }
    }

    fun stopLocalRuntime() {
        stopLocalRuntimeService()
        settings.serverMode = "remote"
        _uiState.update { it.copy(serverMode = "remote", screen = AppScreen.SETUP, loading = false, error = null, localError = null) }
    }

    private fun stopLocalRuntimeService() {
        val intent = Intent(getApplication<Application>(), LocalRuntimeService::class.java).apply {
            action = LocalRuntimeService.ACTION_STOP
        }
        runCatching { getApplication<Application>().startService(intent) }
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

    fun deleteAccount() {
        viewModelScope.launch(Dispatchers.IO) {
            try {
                api.deleteAccount()
            } catch (e: Exception) {
                _uiState.update { it.copy(toast = e.message ?: "Could not delete account") }
                return@launch
            }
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
                    profileName = "",
                    profileEmail = "",
                    profileUserId = "",
                    tasks = emptyList(),
                    chatMessages = emptyList(),
                    activeConversationId = "",
                    isStreaming = false,
                    usage = null,
                    tokensText = "0",
                    profileState = null,
                    profileSubpage = "",
                    toast = "Account deleted",
                )
            }
        }
    }

    fun openProfile() {
        _uiState.update { it.copy(screen = AppScreen.PROFILE, error = null, profileSubpage = "", subError = null) }
        viewModelScope.launch {
            val profile = runCatching { api.profileState() }.getOrNull()
            val usage = runCatching { api.usage() }.getOrNull()
            applyProfile(profile, usage, null)
        }
    }

    fun openScheduledFromChat() {
        _uiState.update { it.copy(screen = AppScreen.PROFILE, profileSubpage = "", subError = null) }
        openProfileSubpage("scheduled")
    }

    fun openConnectorsFromChat() {
        _uiState.update { it.copy(screen = AppScreen.PROFILE, profileSubpage = "", subError = null) }
        openProfileSubpage("connectors")
    }

    suspend fun reloadProjects() {
        val data = api.projects()
        val projects = data.arr("projects")?.mapNotNull { it as? JsonObject } ?: emptyList()
        _uiState.update { it.copy(projects = projects, subLoading = false, subError = null) }
    }

    fun loadProjectsForTaskMenu() {
        viewModelScope.launch {
            try { reloadProjects() } catch (e: Exception) { showToast(e.message ?: "Could not load projects") }
        }
    }

    fun createProject(name: String) {
        if (name.trim().isBlank()) return showToast("Project name is required")
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageProject("create", name = name.trim(), targetSessionId = _uiState.value.activeConversationId)
                reloadProjects()
                _uiState.update { it.copy(toast = "Project created") }
            } catch (e: Exception) { _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not create project") } }
        }
    }

    fun deleteProject(projectId: String) {
        viewModelScope.launch {
            try {
                api.manageProject("delete", projectId = projectId)
                reloadProjects()
                showToast("Project deleted")
            } catch (e: Exception) { showToast(e.message ?: "Could not delete project") }
        }
    }

    fun assignCurrentTaskToProject(projectId: String) {
        viewModelScope.launch {
            try {
                api.manageProject("assign", projectId = projectId, targetSessionId = _uiState.value.activeConversationId)
                val meta = api.sessionMeta()
                _uiState.update { state ->
                    val name = meta.str("project_name")
                    state.copy(
                        sessionMeta = meta,
                        tasks = state.tasks.map { if (it.sessionId == state.activeConversationId) it.copy(projectName = name) else it },
                        toast = if (name.isBlank()) "Removed from project" else "Added to project: $name",
                    )
                }
            } catch (e: Exception) { showToast(e.message ?: "Could not update project") }
        }
    }

    fun closeProfile() {
        _uiState.update { it.copy(screen = AppScreen.HOME, profileSubpage = "", subError = null) }
        refreshHome()
    }

    fun openProfileSubpage(name: String) {
        _uiState.update { it.copy(profileSubpage = name, subError = null, subLoading = true) }
        viewModelScope.launch {
            try {
                when (name) {
                    "skills" -> reloadSkills()
                    "connectors" -> reloadConnectors()
                    "data-controls" -> {
                        val data = api.dataControls()
                        _uiState.update { it.copy(dataControls = data, subLoading = false) }
                    }
                    "eval" -> {
                        val data = api.eval()
                        _uiState.update { it.copy(evalData = data, subLoading = false) }
                    }
                    "wallet" -> {
                        val data = api.wallet()
                        _uiState.update { it.copy(walletData = data, subLoading = false) }
                    }
                    "cloud-browser" -> {
                        val data = api.browserCookies()
                        _uiState.update { it.copy(browserData = data, subLoading = false) }
                    }
                    "scheduled" -> {
                        val data = api.cron()
                        val jobs = data.arr("jobs")?.mapNotNull { it as? JsonObject } ?: emptyList()
                        _uiState.update { it.copy(cronJobs = jobs, subLoading = false) }
                    }
                    "projects" -> reloadProjects()
                    "account" -> {
                        val profile = api.profileState()
                        val projects = api.projects()
                        applyProfile(profile, _uiState.value.usage, null)
                        _uiState.update { it.copy(projects = projects.arr("projects")?.mapNotNull { item -> item as? JsonObject } ?: emptyList(), subLoading = false) }
                    }
                    "clear-cache" -> _uiState.update { it.copy(subLoading = false) }
                    else -> {
                        val profile = api.profileState()
                        applyProfile(profile, _uiState.value.usage, null)
                        _uiState.update { it.copy(subLoading = false) }
                    }
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message ?: "Could not load data") }
            }
        }
    }

    fun closeProfileSubpage() {
        _uiState.update { it.copy(profileSubpage = "", subError = null, subLoading = false) }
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
                val meta = runCatching { api.sessionMeta() }.getOrNull()
                val sid = history.str("session_id").ifBlank { task.sessionId }
                if (sid.isNotBlank()) settings.setConversationId(sid)
                val messages = parseMessages(history)
                _uiState.update {
                    it.copy(
                        screen = AppScreen.CHAT,
                        activeConversationId = sid,
                        chatMessages = messages,
                        sessionMeta = meta,
                        composerDraft = "",
                        executionIntro = "",
                        executionDraft = "",
                        executionSteps = emptyList(),
                        livePreview = null,
                        chatArtifacts = emptyList(),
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
                val meta = runCatching { api.sessionMeta() }.getOrNull()
                _uiState.update {
                    it.copy(
                        screen = AppScreen.CHAT,
                        activeConversationId = sid,
                        chatMessages = emptyList(),
                        sessionMeta = meta,
                        composerDraft = "",
                        executionIntro = "",
                        executionDraft = "",
                        executionSteps = emptyList(),
                        livePreview = null,
                        chatArtifacts = emptyList(),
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

    fun openFiles() {
        _uiState.update { it.copy(screen = AppScreen.FILES, loading = true, error = null, editingFile = "") }
        viewModelScope.launch {
            try {
                val data = api.files()
                val files = data.arr("files")?.mapNotNull { element ->
                    val file = element as? JsonObject ?: return@mapNotNull null
                    WorkspaceFile(file.str("name").ifBlank { file.str("path") }, file.long("size"))
                } ?: emptyList()
                _uiState.update { it.copy(files = files, loading = false) }
            } catch (e: Exception) {
                _uiState.update { it.copy(loading = false, toast = e.message ?: "Could not load files") }
            }
        }
    }

    fun openFile(name: String) {
        _uiState.update { it.copy(editorLoading = true, editingFile = name, editorContent = "") }
        viewModelScope.launch {
            try {
                val data = api.readFile(name)
                _uiState.update {
                    it.copy(
                        editorLoading = false,
                        editingFile = data.str("name").ifBlank { name },
                        editorContent = data.str("content"),
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(editorLoading = false, toast = e.message ?: "Could not open file") }
            }
        }
    }

    fun updateEditorContent(content: String) {
        _uiState.update { it.copy(editorContent = content) }
    }

    fun saveEditorFile() {
        val name = _uiState.value.editingFile
        val content = _uiState.value.editorContent
        if (name.isBlank()) return
        viewModelScope.launch {
            _uiState.update { it.copy(editorLoading = true) }
            try {
                api.writeFile(name, content)
                val data = api.files()
                val files = data.arr("files")?.mapNotNull { element ->
                    val file = element as? JsonObject ?: return@mapNotNull null
                    WorkspaceFile(file.str("name").ifBlank { file.str("path") }, file.long("size"))
                } ?: emptyList()
                _uiState.update { it.copy(editorLoading = false, files = files, toast = "File saved") }
            } catch (e: Exception) {
                _uiState.update { it.copy(editorLoading = false, toast = e.message ?: "Could not save file") }
            }
        }
    }

    fun closeFiles() {
        _uiState.update { it.copy(screen = AppScreen.HOME, editingFile = "", editorContent = "") }
    }

    fun closeFileEditor() {
        _uiState.update { it.copy(editingFile = "", editorContent = "", editorLoading = false) }
    }

    fun createScheduledTask(name: String, prompt: String, recurrence: String, time: String) {
        if (prompt.trim().isBlank()) {
            showToast("Please enter a prompt")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                api.createScheduledTask(name, prompt, recurrence, time)
                val data = api.cron()
                val jobs = data.arr("jobs")?.mapNotNull { it as? JsonObject } ?: emptyList()
                _uiState.update { it.copy(cronJobs = jobs, subLoading = false, toast = "Scheduled task saved") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, toast = e.message ?: "Could not schedule task") }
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
                composerDraft = "",
                executionIntro = "",
                executionDraft = "",
                executionSteps = emptyList(),
                livePreview = null,
                chatArtifacts = emptyList(),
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
                                        content = it.content.ifBlank { "The server closed the response stream before sending a reply. Check the provider API key and server logs, then try again." },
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
                    val current = _uiState.value
                    val currentReply = current.chatMessages.firstOrNull { it.id == assistantId }?.content.orEmpty()
                    val streamClosedEarly = e.message.orEmpty().contains("closed the response stream", ignoreCase = true)
                    if (streamClosedEarly && currentReply.isBlank() && current.executionSteps.isEmpty()) {
                        runCatching { api.chatOnce(message) }
                            .onSuccess { response ->
                                val reply = response.str("reply")
                                if (reply.isNotBlank()) {
                                    _uiState.update { state ->
                                        state.copy(
                                            chatMessages = state.chatMessages.map { item ->
                                                if (item.id == assistantId) item.copy(content = reply, streaming = false) else item
                                            },
                                            isStreaming = false,
                                            statusText = "",
                                            toast = "Response stream recovered",
                                        )
                                    }
                                }
                            }
                    }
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
        val introToken = event.str("intro_token")
        val progressNote = event.str("progress_note")
        val toolPreparing = event.obj("tool_preparing")
        val livePreview = event.obj("live_preview")
        val artifact = if ("file" in event || "site" in event) event else null
        val reply = event.str("reply").ifBlank { event.str("text").ifBlank { event.str("content") } }

        _uiState.update { state ->
            var messages = state.chatMessages
            var streaming = state.isStreaming
            var statusText = state.statusText
            var tasks = state.tasks
            var executionIntro = state.executionIntro
            var executionDraft = state.executionDraft
            var steps = state.executionSteps
            var preview = state.livePreview
            var artifacts = state.chatArtifacts
            var sessionMeta = state.sessionMeta

            if (sessionTitle.isNotBlank()) {
                tasks = tasks.map { if (it.sessionId == state.activeConversationId) it.copy(title = sessionTitle) else it }
                sessionMeta = JsonObject((sessionMeta?.toMutableMap() ?: mutableMapOf()).apply {
                    put("title", JsonPrimitive(sessionTitle))
                })
            }
            if (status.isNotBlank()) statusText = status
            if (toolProgress.isNotBlank()) statusText = toolProgress
            if (toolStep != null) statusText = "Running ${toolStep.str("name")}"
            if (toolResult != null) statusText = "Completed ${toolResult.str("name")}"

            if (reset) executionDraft = ""
            if (token.isNotBlank()) executionDraft += token
            if (introToken.isNotBlank()) executionIntro += introToken
            if ("intro_reset" in event) executionIntro = event.str("intro")
            if ("intro" in event) executionIntro = event.str("intro")
            if (progressNote.isNotBlank()) executionDraft = progressNote
            if (toolPreparing != null) {
                val name = toolPreparing.str("name").ifBlank { "tool" }
                val callId = toolPreparing.str("call_id").ifBlank { "$name-${steps.size}" }
                val args = toolPreparing.obj("arguments")
                steps = steps + ChatExecutionStep(callId, name, executionLabel(name, args), "preparing")
            }
            if (toolStep != null) {
                val name = toolStep.str("name").ifBlank { "tool" }
                val callId = toolStep.str("call_id").ifBlank { "$name-${steps.size}" }
                val args = toolStep.obj("arguments")
                val index = steps.indexOfLast { it.callId == callId || (it.tool == name && it.state == "preparing") }
                val step = ChatExecutionStep(callId, name, executionLabel(name, args), "running")
                steps = if (index >= 0) steps.toMutableList().also { it[index] = step } else steps + step
                executionDraft = ""
            }
            if (toolResult != null) {
                val name = toolResult.str("name")
                val callId = toolResult.str("call_id")
                val index = steps.indexOfLast { (callId.isNotBlank() && it.callId == callId) || (callId.isBlank() && it.tool == name && it.state in setOf("running", "preparing")) }
                if (index >= 0) {
                    val current = steps[index]
                    steps = steps.toMutableList().also {
                        it[index] = current.copy(
                            state = toolResult.str("state").ifBlank { "completed" },
                            preview = toolResult.str("preview").take(1200),
                        )
                    }
                }
            }
            if (livePreview != null) {
                preview = ChatLivePreview(
                    tab = livePreview.str("tab").ifBlank { "workspace" },
                    title = livePreview.str("title"),
                    status = livePreview.str("status").ifBlank { "working" },
                    command = livePreview.str("command"),
                    path = livePreview.str("path"),
                    url = livePreview.str("url"),
                    text = livePreview.str("text"),
                    content = livePreview.str("content"),
                    output = livePreview.str("output"),
                )
            }
            if (artifact != null) artifacts = artifacts + artifact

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
                steps = steps.map { if (it.state == "running" || it.state == "preparing") it.copy(state = "stopped") else it }
            } else if (error.isNotBlank()) {
                messages = messages.map {
                    if (it.id == assistantId) it.copy(content = "Request failed: $error", streaming = false) else it
                }
                streaming = false
                statusText = "Failed"
                steps = steps.map { if (it.state == "running" || it.state == "preparing") it.copy(state = "failed") else it }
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
                steps = steps.map { if (it.state == "running" || it.state == "preparing") it.copy(state = "unconfirmed") else it }
            }

            state.copy(
                chatMessages = messages,
                sessionMeta = sessionMeta,
                isStreaming = streaming,
                statusText = statusText,
                tasks = tasks,
                executionIntro = executionIntro,
                executionDraft = executionDraft,
                executionSteps = steps,
                livePreview = preview,
                chatArtifacts = artifacts,
            )
        }
    }

    private fun executionLabel(tool: String, args: JsonObject?): String {
        val labels = mapOf(
            "write_workspace_file" to "Write file", "read_workspace_file" to "Read file",
            "run_linux_command" to "Run command", "run_python_code" to "Run Python",
            "webapp_publish" to "Publish preview", "verify_work" to "Verify work",
            "deliver_file" to "Deliver file", "web_search" to "Search the web",
            "browse_url" to "Browse page", "browser_open" to "Open page",
        )
        val detail = args?.str("path").orEmpty().ifBlank { args?.str("command").orEmpty() }
            .ifBlank { args?.str("url").orEmpty() }.ifBlank { args?.str("query").orEmpty() }
        return (labels[tool] ?: tool.replace('_', ' ')).let { if (detail.isBlank()) it else "$it: ${detail.take(100)}" }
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
        refreshUsage()
    }

    fun refreshUsage() {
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

    fun renameCurrentTask(title: String) {
        val clean = title.trim()
        if (clean.isBlank()) return showToast("Task name is required")
        viewModelScope.launch {
            try {
                val meta = api.updateSessionMeta(buildJsonObject { put("title", clean) })
                _uiState.update { state -> state.copy(sessionMeta = meta, tasks = state.tasks.map { if (it.sessionId == state.activeConversationId) it.copy(title = clean) else it }, toast = "Task renamed") }
            } catch (e: Exception) { showToast(e.message ?: "Could not rename task") }
        }
    }

    fun toggleCurrentTaskFlag(flag: String) {
        if (flag !in setOf("pinned", "starred", "archived")) return
        val next = !(_uiState.value.sessionMeta?.bool(flag) ?: false)
        viewModelScope.launch {
            try {
                val meta = api.updateSessionMeta(buildJsonObject { put(flag, next) })
                _uiState.update { state ->
                    state.copy(
                        sessionMeta = meta,
                        tasks = state.tasks.map { task ->
                            if (task.sessionId == state.activeConversationId && flag == "starred") task.copy(starred = next) else task
                        },
                        toast = when (flag) {
                            "pinned" -> if (next) "Task pinned" else "Task unpinned"
                            "starred" -> if (next) "Added to favorites" else "Removed from favorites"
                            else -> if (next) "Task archived" else "Task unarchived"
                        },
                    )
                }
            } catch (e: Exception) { showToast(e.message ?: "Could not update task") }
        }
    }

    fun quoteCurrentTask() {
        val snippet = _uiState.value.chatMessages.lastOrNull { it.role == "assistant" }?.content.orEmpty().take(200)
        viewModelScope.launch {
            try {
                val result = api.newSession()
                val sid = result.str("session_id")
                if (sid.isNotBlank()) settings.setConversationId(sid)
                val meta = runCatching { api.sessionMeta() }.getOrNull()
                _uiState.update { it.copy(
                    screen = AppScreen.CHAT,
                    activeConversationId = sid,
                    chatMessages = emptyList(),
                    sessionMeta = meta,
                    composerDraft = if (snippet.isBlank()) "" else "Following up on previous task:\n\"$snippet\"\n\n",
                    isStreaming = false,
                    executionSteps = emptyList(),
                    livePreview = null,
                    chatArtifacts = emptyList(),
                    toast = "Started a new task with a quote",
                ) }
            } catch (e: Exception) { showToast(e.message ?: "Could not start a new task") }
        }
    }

    fun deleteCurrentTask() {
        viewModelScope.launch {
            try {
                val result = api.deleteCurrentSession()
                val sid = result.str("new_session_id")
                if (sid.isNotBlank()) settings.setConversationId(sid)
                val history = api.history()
                val meta = runCatching { api.sessionMeta() }.getOrNull()
                _uiState.update { it.copy(
                    screen = AppScreen.CHAT,
                    activeConversationId = sid,
                    chatMessages = parseMessages(history),
                    sessionMeta = meta,
                    executionSteps = emptyList(),
                    livePreview = null,
                    chatArtifacts = emptyList(),
                    isStreaming = false,
                    toast = "Task deleted",
                ) }
            } catch (e: Exception) { showToast(e.message ?: "Could not delete task") }
        }
    }

    fun selectModel(mode: String) {
        val selection = when (mode) {
            "max" -> Triple("gemini", "gemini-2.5-pro", "Ethos Max")
            "standard" -> Triple("gemini", "gemini-2.5-flash", "Ethos Standard")
            else -> Triple("gemini", "gemini-2.5-flash", "Ethos Lite")
        }
        viewModelScope.launch {
            try {
                api.updateModelSettings(
                    provider = selection.first,
                    model = selection.second,
                    enableReflection = mode != "lite",
                    enableCache = mode == "lite",
                )
                _uiState.update { it.copy(modelLabel = selection.third, toast = "Switched to ${selection.third}") }
            } catch (e: Exception) {
                _uiState.update { it.copy(toast = e.message ?: "Could not change model") }
            }
        }
    }

    fun discoverCustomModels(provider: String, baseUrl: String, apiKey: String) {
        _uiState.update { it.copy(discoveredModels = emptyList(), discoveringModels = true, modelDiscoveryError = null) }
        viewModelScope.launch {
            try {
                val result = api.discoverModels(provider, baseUrl.trim(), apiKey.trim())
                val models = result.arr("models").orEmpty().mapNotNull { item ->
                    when (item) {
                        is JsonPrimitive -> item.contentOrNull
                        is JsonObject -> item.str("id").ifBlank { item.str("name") }
                        else -> null
                    }
                }.filter(String::isNotBlank).distinct()
                val message = result.str("message")
                _uiState.update { it.copy(
                    discoveredModels = models,
                    discoveringModels = false,
                    modelDiscoveryError = if (models.isEmpty()) message.ifBlank { "No models were returned. Check the API URL and key, or enter a model ID manually." } else null,
                    toast = if (models.isNotEmpty()) "Loaded ${models.size} models" else it.toast,
                ) }
            } catch (error: Exception) {
                _uiState.update { it.copy(discoveringModels = false, modelDiscoveryError = error.message ?: "Could not load models") }
            }
        }
    }

    fun selectCustomModel(provider: String, baseUrl: String, apiKey: String, model: String, displayName: String) {
        if (provider.isBlank() || baseUrl.isBlank() || model.isBlank()) {
            showToast("Enter the provider, base URL, and model")
            return
        }
        val normalizedBaseUrl = baseUrl.trim().trimEnd('/').let { value ->
            listOf("/chat/completions", "/responses", "/models").firstOrNull { value.endsWith(it, ignoreCase = true) }
                ?.let { value.dropLast(it.length).trimEnd('/') } ?: value
        }
        viewModelScope.launch {
            _uiState.update { it.copy(loading = true, toast = null) }
            try {
                api.updateModelSettings(
                    provider = provider,
                    model = model,
                    enableReflection = false,
                    enableCache = false,
                    baseUrl = normalizedBaseUrl,
                    apiKey = apiKey.trim(),
                    apiMode = "auto",
                    reinitLlm = true,
                )
                val label = displayName.trim().ifBlank { "$provider · $model" }
                _uiState.update { it.copy(modelLabel = label, loading = false, toast = "Connected to $label") }
            } catch (error: Exception) {
                _uiState.update { it.copy(loading = false, toast = error.message ?: "Could not configure this provider") }
            }
        }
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

    private fun stringList(element: JsonElement?): List<String> {
        val array = element as? JsonArray ?: return emptyList()
        return array.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
    }

    private fun saveProfilePatch(patch: JsonObject, toast: String? = null) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val updated = api.updateProfileState(patch)
                applyProfile(updated, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = toast ?: it.toast) }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message ?: "Save failed",
                        toast = e.message ?: "Save failed",
                    )
                }
            }
        }
    }

    fun updateProfileName(name: String) {
        val clean = name.trim()
        if (clean.isBlank()) {
            showToast("Name is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.updateAccount(name = clean)
                val profile = api.profileState()
                settings.userName = clean
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = "Name saved") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Save failed") }
            }
        }
    }

    fun updateProfileEmail(email: String) {
        val clean = email.trim()
        if (clean.isBlank()) {
            showToast("Email is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.updateAccount(email = clean)
                val profile = api.profileState()
                settings.userEmail = clean
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = "Email saved") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Save failed") }
            }
        }
    }

    fun updatePassword(password: String) {
        if (password.length < 6) {
            showToast("Password must be at least 6 characters")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.updateAccount(newPassword = password)
                _uiState.update { it.copy(subLoading = false, toast = "Password updated") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not update password") }
            }
        }
    }

    fun cycleAvatarColor() {
        val colors = listOf("#0d7c66", "#2563eb", "#7c3aed", "#db2777", "#d97706")
        val current = _uiState.value.profileState?.obj("preferences")?.str("avatar_color")
            ?.ifBlank { null } ?: _uiState.value.avatarColor
        val next = colors[(colors.indexOf(current.lowercase()).takeIf { it >= 0 }?.plus(1) ?: 0) % colors.size]
        saveProfilePatch(
            buildJsonObject {
                put("preferences", buildJsonObject { put("avatar_color", next) })
            },
        )
    }

    fun addVoiceWord(value: String) {
        val parts = value.split(",", "\n").map { it.trim() }.filter { it.isNotBlank() }
        if (parts.isEmpty()) return
        val existing = stringList(_uiState.value.profileState?.get("voice_dictionary"))
        val words = (existing + parts).map { JsonPrimitive(it) }
        saveProfilePatch(
            buildJsonObject { put("voice_dictionary", JsonArray(words)) },
        )
    }

    fun removeVoiceWord(index: Int) {
        val existing = stringList(_uiState.value.profileState?.get("voice_dictionary"))
        val words = existing.filterIndexed { i, _ -> i != index }.map { JsonPrimitive(it) }
        saveProfilePatch(
            buildJsonObject { put("voice_dictionary", JsonArray(words)) },
        )
    }

    fun addKnowledgeItem(title: String, content: String) {
        if (content.trim().isBlank()) {
            showToast("Content is required")
            return
        }
        val knowledge = _uiState.value.profileState?.obj("knowledge")
        val items = (knowledge?.arr("items") ?: JsonArray(emptyList())).toMutableList()
        items.add(
            buildJsonObject {
                put("title", title.trim().ifBlank { "Note" })
                put("content", content.trim())
                put("enabled", true)
            },
        )
        val patch = buildJsonObject {
            put(
                "knowledge",
                buildJsonObject {
                    put("enabled", knowledge?.bool("enabled") ?: true)
                    put("items", JsonArray(items))
                },
            )
        }
        saveProfilePatch(patch, "Knowledge added")
    }

    fun deleteKnowledgeItem(index: Int) {
        val knowledge = _uiState.value.profileState?.obj("knowledge")
        val items = (knowledge?.arr("items") ?: JsonArray(emptyList()))
            .filterIndexed { i, _ -> i != index }
        val patch = buildJsonObject {
            put(
                "knowledge",
                buildJsonObject {
                    put("enabled", knowledge?.bool("enabled") ?: true)
                    put("items", JsonArray(items))
                },
            )
        }
        saveProfilePatch(patch)
    }

    fun toggleKnowledgeItem(index: Int, enabled: Boolean) {
        val knowledge = _uiState.value.profileState?.obj("knowledge")
        val items = (knowledge?.arr("items") ?: JsonArray(emptyList())).mapIndexed { i, el ->
            if (i == index && el is JsonObject) {
                JsonObject(el.toMutableMap().apply { put("enabled", JsonPrimitive(enabled)) })
            } else el
        }
        val patch = buildJsonObject {
            put(
                "knowledge",
                buildJsonObject {
                    put("enabled", knowledge?.bool("enabled") ?: true)
                    put("items", JsonArray(items))
                },
            )
        }
        saveProfilePatch(patch)
    }

    fun toggleKnowledgeEnabled(enabled: Boolean) {
        saveProfilePatch(
            buildJsonObject {
                put("knowledge", buildJsonObject { put("enabled", enabled) })
            },
        )
    }

    fun addWorkflowEmail(alias: String, instruction: String) {
        if (alias.trim().isBlank()) {
            showToast("Alias is required")
            return
        }
        val mail = _uiState.value.profileState?.obj("mail_ethos")
        val workflows = (mail?.arr("workflows") ?: JsonArray(emptyList())).toMutableList()
        workflows.add(
            buildJsonObject {
                put("alias", alias.trim())
                put("instruction", instruction.trim())
            },
        )
        saveProfilePatch(
            buildJsonObject {
                put("mail_ethos", buildJsonObject { put("workflows", JsonArray(workflows)) })
            },
        )
    }

    fun removeWorkflowEmail(index: Int) {
        val mail = _uiState.value.profileState?.obj("mail_ethos")
        val workflows = (mail?.arr("workflows") ?: JsonArray(emptyList()))
            .filterIndexed { i, _ -> i != index }
        saveProfilePatch(
            buildJsonObject {
                put("mail_ethos", buildJsonObject { put("workflows", JsonArray(workflows)) })
            },
        )
    }

    fun addApprovedSender(email: String) {
        val clean = email.trim()
        if (clean.isBlank()) {
            showToast("Email is required")
            return
        }
        val mail = _uiState.value.profileState?.obj("mail_ethos")
        val senders = stringList(mail?.get("approved_senders")).toMutableList()
        if (!senders.contains(clean)) senders.add(clean)
        saveProfilePatch(
            buildJsonObject {
                put(
                    "mail_ethos",
                    buildJsonObject {
                        put("approved_senders", JsonArray(senders.map { JsonPrimitive(it) }))
                    },
                )
            },
        )
    }

    fun removeApprovedSender(index: Int) {
        val mail = _uiState.value.profileState?.obj("mail_ethos")
        val senders = stringList(mail?.get("approved_senders"))
            .filterIndexed { i, _ -> i != index }
        saveProfilePatch(
            buildJsonObject {
                put(
                    "mail_ethos",
                    buildJsonObject {
                        put("approved_senders", JsonArray(senders.map { JsonPrimitive(it) }))
                    },
                )
            },
        )
    }

    fun triggerMailTask(subject: String, body: String) {
        if (body.trim().isBlank()) {
            showToast("Task instructions are required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.triggerMail(subject.trim().ifBlank { "Email Task" }, body.trim())
                val profile = api.profileState()
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = "Email queued in Mail Ethos") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not queue email task",
                    )
                }
            }
        }
    }

    private suspend fun reloadSkills() {
        val data = api.skills()
        val list = data.arr("skills")?.mapNotNull { it as? JsonObject } ?: emptyList()
        _uiState.update { it.copy(skills = list, subLoading = false, subError = null) }
    }

    fun toggleSkill(name: String, enabled: Boolean) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageSkill("toggle", name, enabled = enabled)
                reloadSkills()
                _uiState.update {
                    it.copy(toast = "$name ${if (enabled) "enabled" else "disabled"}")
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not update skill") }
            }
        }
    }

    fun createSkill(name: String, description: String) {
        if (name.trim().isBlank()) {
            showToast("Skill name is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageSkill("create", name.trim(), description.trim())
                reloadSkills()
                _uiState.update { it.copy(toast = "Skill created") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not create skill") }
            }
        }
    }

    fun deleteSkill(name: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageSkill("delete", name)
                reloadSkills()
                _uiState.update { it.copy(toast = "Skill deleted") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not delete skill") }
            }
        }
    }

    private suspend fun reloadConnectors() {
        val data = api.connectors()
        val list = data.arr("connectors")?.mapNotNull { it as? JsonObject } ?: emptyList()
        _uiState.update { it.copy(connectors = list, subLoading = false, subError = null) }
    }

    fun toggleConnector(id: String, enabled: Boolean) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageConnector("toggle", id = id, enabled = enabled)
                reloadConnectors()
                _uiState.update { it.copy(toast = if (enabled) "Connector enabled" else "Connector disabled") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not update connector") }
            }
        }
    }

    fun addConnector(name: String) {
        if (name.trim().isBlank()) {
            showToast("Connector name is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageConnector("add", name = name.trim())
                reloadConnectors()
                _uiState.update { it.copy(toast = "Added ${name.trim()}") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not add connector") }
            }
        }
    }

    fun refreshDataControls() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                val data = api.dataControls()
                _uiState.update { it.copy(dataControls = data, subLoading = false, subError = null) }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message) }
            }
        }
    }

    fun runDataControlAction(action: String, sessionId: String = "", fileName: String = "") {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                api.dataControlAction(action, sessionId, fileName)
                val data = api.dataControls()
                _uiState.update { it.copy(dataControls = data, subLoading = false, toast = "Updated") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Action failed") }
            }
        }
    }

    fun setBudget(limitUsd: Double) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                api.setBudget(limitUsd)
                val data = api.wallet()
                val profile = runCatching { api.profileState() }.getOrNull()
                if (profile != null) applyProfile(profile, _uiState.value.usage, null)
                _uiState.update { it.copy(walletData = data, subLoading = false, toast = "Budget limit updated") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not update budget") }
            }
        }
    }

    fun setCloudPersist(enabled: Boolean) {
        saveProfilePatch(
            buildJsonObject {
                put("cloud_browser", buildJsonObject { put("persist_login", enabled) })
            },
            toast = "Cloud Browser setting saved",
        )
    }

    fun clearBrowserCookies() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                api.clearBrowserCookies()
                val data = api.browserCookies()
                val profile = api.profileState()
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update {
                    it.copy(browserData = data, subLoading = false, toast = "Browser cookies cleared")
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not clear cookies") }
            }
        }
    }

    fun clearCache() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true) }
            try {
                api.clearCache()
                val usage = runCatching { api.usage() }.getOrNull()
                _uiState.update {
                    it.copy(
                        usage = usage ?: it.usage,
                        subLoading = false,
                        toast = "Cache cleared",
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not clear cache") }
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
