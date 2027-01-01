package ai.ethos.agent.ui

import android.app.Application
import android.content.Intent
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.core.content.ContextCompat
import ai.ethos.agent.data.LocalApiKeyStore
import ai.ethos.agent.data.EthosApi
import ai.ethos.agent.data.EthosApiException
import ai.ethos.agent.data.EthosPreferencePolicy
import ai.ethos.agent.data.EthosSettings
import ai.ethos.agent.data.PersistentCookieJar
import ai.ethos.agent.data.ServerUrlPolicy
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
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put

enum class AppScreen {
    LOADING,
    SETUP,
    LOGIN,
    HOME,
    CHAT,
    PROFILE,
    FILES,
}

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

data class PendingConfirmation(
    val id: String,
    val tool: String,
    val reason: String,
    val argumentsSummary: String,
)

data class ResumableTask(
    val sessionId: String,
    val goal: String,
    val remainingSteps: Int,
    val savedAt: String,
)

data class EthosUiState(
    val screen: AppScreen = AppScreen.LOADING,
    val serverMode: String = "remote",
    val remoteUrl: String = "",
    val loading: Boolean = false,
    val error: String? = null,
    val toast: String? = null,
    val authenticated: Boolean = false,
    val accountMode: Boolean = false,
    val userName: String = "",
    val userEmail: String = "",
    val userId: String = "",
    val userPlan: String = "free",
    val tasks: List<TaskSummary> = emptyList(),
    val taskSearchQuery: String = "",
    val taskSearchResults: List<TaskSummary>? = null,
    val activeConversationId: String = "",
    val chatMessages: List<ChatMessage> = emptyList(),
    val executionIntro: String = "",
    val executionDraft: String = "",
    val executionSteps: List<ChatExecutionStep> = emptyList(),
    val livePreview: ChatLivePreview? = null,
    val chatArtifacts: List<JsonObject> = emptyList(),
    val currentPlan: JsonObject? = null,
    val pendingConfirmation: PendingConfirmation? = null,
    val confirmingConfirmationId: String? = null,
    val resumableTasks: List<ResumableTask> = emptyList(),
    val queuedMessages: List<String> = emptyList(),
    val isStreaming: Boolean = false,
    val statusText: String = "",
    val modelLabel: String = "Ethos Lite",
    val modelProvider: String = "gemini",
    val modelId: String = "",
    val modelBaseUrl: String = "",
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
    val templates: List<JsonObject> = emptyList(),
    val connectors: List<JsonObject> = emptyList(),
    val dataControls: JsonObject? = null,
    val evalData: JsonObject? = null,
    val walletData: JsonObject? = null,
    val adminData: JsonObject? = null,
    val adminToken: String = "",
    val managedApps: JsonObject? = null,
    val serverVersion: String = "",
    val cloudComputers: CloudComputerState = CloudComputerState(),
    val browserData: JsonObject? = null,
    val phoneInfo: JsonObject? = null,
    val phoneCommandOutput: String = "",
    val knowledgeSearchResults: List<JsonObject> = emptyList(),
    val cronJobs: List<JsonObject> = emptyList(),
    val projects: List<JsonObject> = emptyList(),
    val sessionProjects: Map<String, String> = emptyMap(),
    val projectActiveId: String = "",
    val projectTasksList: List<ProjectTask> = emptyList(),
    val projectMemory: Map<String, List<String>> = emptyMap(),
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
    private var pendingSteerMessage: String? = null
    private val preferenceSyncMutex = Mutex()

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

    private fun normalizeUrl(raw: String): String? = ServerUrlPolicy.normalize(raw)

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
                    accountMode = true,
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
                    accountMode = false,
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
        val modelProvider = model?.str("provider").orEmpty()
        val modelName = model?.str("model").orEmpty()
        val modelBaseUrl = model?.str("base_url").orEmpty()
        val modelLabel = if (model != null) {
            ModelPresetPolicy.labelFor(modelProvider, modelName, model.bool("enable_reflection"))
        } else {
            _uiState.value.modelLabel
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
                modelProvider = modelProvider.ifBlank { it.modelProvider },
                modelId = modelName.ifBlank { it.modelId },
                modelBaseUrl = modelBaseUrl,
            )
        }
        reloadResumableTasks()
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
        val languageDecision = EthosPreferencePolicy.resolve(
            localValue = settings.language,
            localExplicit = settings.languageExplicit,
            serverValue = prefs?.str("language"),
        )
        val appearanceDecision = EthosPreferencePolicy.resolve(
            localValue = settings.appearance,
            localExplicit = settings.appearanceExplicit,
            serverValue = prefs?.str("appearance"),
        )
        if (languageDecision.persistLocal) settings.adoptLanguageFromServer(languageDecision.value)
        if (appearanceDecision.persistLocal) settings.adoptAppearanceFromServer(appearanceDecision.value)
        if (languageDecision.syncNeeded) settings.markLanguageSyncPending()
        if (appearanceDecision.syncNeeded) settings.markAppearanceSyncPending()
        val language = languageDecision.value
        val appearance = appearanceDecision.value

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
        if (languageDecision.syncNeeded || appearanceDecision.syncNeeded ||
            settings.languageSyncPending || settings.appearanceSyncPending
        ) {
            syncPreferences()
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
            // The API key stays in the Android Keystore-backed store; the
            // service reads it from there instead of receiving it via Intent.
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
                        accountMode = true,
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
                    accountMode = false,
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
                    currentPlan = null,
                    pendingConfirmation = null,
                    confirmingConfirmationId = null,
                    resumableTasks = emptyList(),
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
                    accountMode = false,
                    userName = "",
                    userEmail = "",
                    userId = "",
                    profileName = "",
                    profileEmail = "",
                    profileUserId = "",
                    tasks = emptyList(),
                    chatMessages = emptyList(),
                    activeConversationId = "",
                    currentPlan = null,
                    pendingConfirmation = null,
                    confirmingConfirmationId = null,
                    resumableTasks = emptyList(),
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
            val health = runCatching { api.healthzInfo() }.getOrNull()
            applyProfile(profile, usage, null)
            val version = health?.str("version").orEmpty()
            if (version.isNotBlank()) {
                _uiState.update { it.copy(serverVersion = version) }
            }
        }
    }

    fun openScheduledFromChat() {
        openProfileAt("scheduled")
    }

    fun openConnectorsFromChat() {
        openProfileAt("connectors")
    }

    suspend fun reloadProjects() {
        val data = api.projects()
        val workspace = ProjectWorkspaceModel.parseProjects(data)
        val projects = data.arr("projects")?.mapNotNull { it as? JsonObject } ?: emptyList()
        val sessions = runCatching { ProjectWorkspaceModel.parseSessions(api.sessions()) }.getOrDefault(emptyList())
        val memory = workspace.projects.associate { project ->
            project.id to runCatching { ProjectWorkspaceModel.parseMemory(api.projectMemory(project.id)) }.getOrDefault(emptyList())
        }
        val meta = runCatching { api.sessionMeta() }.getOrNull()
        val currentName = meta?.str("project_name").orEmpty()
        val activeSid = _uiState.value.activeConversationId.ifBlank { meta?.str("session_id").orEmpty() }
        val activeId = ProjectWorkspaceModel.activeProjectId(
            currentSessionId = activeSid,
            sessionProjects = workspace.sessionProjects,
            projects = workspace.projects,
            currentProjectName = currentName,
            fallbackActiveId = workspace.activeProjectId,
        )
        _uiState.update {
            it.copy(
                projects = projects,
                sessionProjects = workspace.sessionProjects,
                projectActiveId = activeId,
                projectTasksList = sessions,
                projectMemory = memory,
                sessionMeta = meta ?: it.sessionMeta,
                subLoading = false,
                subError = null,
            )
        }
    }

    fun loadProjectsForTaskMenu() {
        viewModelScope.launch {
            try { reloadProjects() } catch (e: Exception) { showToast(e.message ?: "Could not load projects") }
        }
    }

    fun createProject(name: String, instructions: String = "") {
        if (name.trim().isBlank()) return showToast("Project name is required")
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageProject(
                    "create",
                    name = name.trim(),
                    instructions = instructions.trim(),
                    targetSessionId = _uiState.value.activeConversationId,
                )
                reloadProjects()
                _uiState.update { it.copy(toast = "Project created") }
            } catch (e: Exception) { _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not create project") } }
        }
    }

    fun updateProject(projectId: String, name: String, instructions: String) {
        if (name.trim().isBlank()) return showToast("Project name is required")
        viewModelScope.launch {
            try {
                api.manageProject("update", projectId = projectId, name = name.trim(), instructions = instructions.trim())
                reloadProjects()
                showToast("Project updated")
            } catch (e: Exception) { showToast(e.message ?: "Could not update project") }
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
                runCatching { reloadProjects() }
            } catch (e: Exception) { showToast(e.message ?: "Could not update project") }
        }
    }

    fun addProjectMemory(projectId: String, content: String) {
        val text = content.trim()
        if (projectId.isBlank() || text.isBlank()) return showToast("Memory content is required")
        viewModelScope.launch {
            try {
                api.manageProjectMemory(projectId, "learn", content = text)
                reloadProjects()
                showToast("Project memory saved")
            } catch (e: Exception) { showToast(e.message ?: "Could not save project memory") }
        }
    }

    fun clearProjectMemory(projectId: String) {
        if (projectId.isBlank()) return
        viewModelScope.launch {
            try {
                api.manageProjectMemory(projectId, "clear")
                reloadProjects()
                showToast("Project memory cleared")
            } catch (e: Exception) { showToast(e.message ?: "Could not clear project memory") }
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
                loadProfileSubpage(name)
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message ?: "Could not load data") }
            }
        }
    }

    fun openProfileAt(name: String) {
        _uiState.update {
            it.copy(
                screen = AppScreen.PROFILE,
                profileSubpage = name,
                subError = null,
                subLoading = true,
            )
        }
        viewModelScope.launch {
            try {
                loadProfileSubpage(name)
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message ?: "Could not load data") }
            }
        }
    }

    private suspend fun loadProfileSubpage(name: String) {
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
            "admin-billing" -> {
                val token = _uiState.value.adminToken.trim()
                if (token.isBlank()) {
                    _uiState.update { it.copy(subLoading = false) }
                } else {
                    val data = api.adminOverview(token)
                    _uiState.update { it.copy(adminData = data, subLoading = false, subError = null) }
                }
            }
            "app-manager" -> {
                _uiState.update {
                    it.copy(
                        managedApps = loadManagedApps(),
                        subLoading = false,
                        subError = null,
                    )
                }
            }
            "my-computer" -> {
                val profile = runCatching { api.profileState() }.getOrNull()
                val sandboxes = api.sandboxes()
                if (profile != null) applyProfile(profile, _uiState.value.usage, null)
                _uiState.update {
                    it.copy(
                        cloudComputers = CloudComputerModel.parse(sandboxes),
                        subLoading = false,
                    )
                }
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
            "models" -> {
                val model = api.modelSettings()
                applyModelSettings(model)
                _uiState.update { it.copy(subLoading = false) }
            }
            "templates" -> {
                val data = api.templates()
                val items = data.arr("templates")?.mapNotNull { it as? JsonObject } ?: emptyList()
                _uiState.update { it.copy(templates = items, subLoading = false) }
            }
            "phone-agent" -> {
                val profile = runCatching { api.profileState() }.getOrNull()
                if (profile != null) applyProfile(profile, _uiState.value.usage, null)
                val info = api.phoneDevices()
                _uiState.update { it.copy(phoneInfo = info, subLoading = false) }
            }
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
    }

    private fun applyModelSettings(model: JsonObject) {
        val provider = model.str("provider")
        val modelName = model.str("model")
        val baseUrl = model.str("base_url")
        val label = ModelPresetPolicy.labelFor(provider, modelName, model.bool("enable_reflection"))
        _uiState.update {
            it.copy(
                modelProvider = provider.ifBlank { it.modelProvider },
                modelId = modelName.ifBlank { it.modelId },
                modelBaseUrl = baseUrl,
                modelLabel = if (modelName.isNotBlank() || provider.isNotBlank()) label else it.modelLabel,
            )
        }
    }

    fun closeProfileSubpage() {
        _uiState.update { it.copy(profileSubpage = "", subError = null, subLoading = false) }
    }

    private suspend fun loadManagedApps(): JsonObject {
        val apps = api.apps().arr("apps") ?: JsonArray(emptyList())
        val games = api.games().arr("games") ?: JsonArray(emptyList())
        val mobile = api.mobileApps().arr("mobile_apps") ?: JsonArray(emptyList())
        return buildJsonObject {
            put("apps", apps)
            put("games", games)
            put("mobile_apps", mobile)
        }
    }

    fun searchTasks(query: String) {
        val clean = query.trim()
        _uiState.update { it.copy(taskSearchQuery = clean, taskSearchResults = null) }
        viewModelScope.launch {
            val data = runCatching { api.sessions(clean) }.getOrNull() ?: return@launch
            if (_uiState.value.taskSearchQuery != clean) return@launch
            val parsed = parseTasks(data)
            _uiState.update {
                if (clean.isBlank()) it.copy(tasks = parsed, taskSearchResults = null)
                else it.copy(taskSearchResults = parsed)
            }
        }
    }

    fun uploadAttachment(fileName: String, bytes: ByteArray) {
        val cleanName = fileName.trim().ifBlank { "attachment" }
        if (bytes.isEmpty()) {
            showToast("File is empty")
            return
        }
        viewModelScope.launch {
            try {
                val res = api.uploadFile(cleanName, bytes)
                val saved = res.str("name").ifBlank { cleanName }
                val note = "Attached file: $saved"
                _uiState.update { state ->
                    val draft = state.composerDraft.trimEnd()
                    val updated = if (draft.isBlank()) "$note\n" else "$draft\n$note\n"
                    state.copy(composerDraft = updated, toast = "Uploaded $saved")
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(toast = e.message ?: "Upload failed")
                }
            }
        }
    }

    fun manageApp(kind: String, action: String, slug: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageApp(kind, action, slug)
                val combined = loadManagedApps()
                val message = when (action) {
                    "delete" -> "Deleted"
                    "export_zip" -> "Export ready"
                    "publish" -> "Published"
                    "unpublish" -> "Unpublished"
                    else -> "Updated"
                }
                _uiState.update {
                    it.copy(managedApps = combined, subLoading = false, toast = message)
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not update app",
                    )
                }
            }
        }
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
            reloadResumableTasks()
        }
    }

    fun loadResumableTasks() {
        viewModelScope.launch { reloadResumableTasks() }
    }

    private suspend fun reloadResumableTasks() {
        val data = runCatching { api.resumeState() }.getOrNull() ?: return
        applyResumableTasks(data)
    }

    private fun applyResumableTasks(data: JsonObject) {
        val raw = data.arr("resumable") ?: data.arr("resumable_tasks") ?: JsonArray(emptyList())
        val tasks = raw.mapNotNull { element ->
            val item = element as? JsonObject ?: return@mapNotNull null
            val sessionId = item.str("session_id")
                .ifBlank { item.str("sessionId") }
                .ifBlank { item.str("id") }
                .trim()
            if (sessionId.isBlank()) return@mapNotNull null
            ResumableTask(
                sessionId = sessionId,
                goal = item.str("goal"),
                remainingSteps = item.int("remaining_steps"),
                savedAt = item.str("saved_at"),
            )
        }
        _uiState.update { it.copy(resumableTasks = tasks) }
    }

    fun resumeTask(sessionId: String) {
        val sid = sessionId.trim()
        if (sid.isBlank()) return
        if (_uiState.value.isStreaming || activeRequestId != null) {
            showToast(localized("Please wait for the current task to finish.", "يرجى الانتظار حتى انتهاء المهمة الحالية."))
            return
        }
        val task = _uiState.value.resumableTasks.firstOrNull { it.sessionId == sid }
        val label = localized("Resume task", "استئناف المهمة") +
            if (task?.goal.isNullOrBlank()) "" else ": ${task?.goal}"
        startMessage("", resume = true, resumeSessionId = sid, displayMessage = label)
    }

    fun confirmPendingTool(approved: Boolean) {
        val pending = _uiState.value.pendingConfirmation ?: return
        val confirmationId = pending.id
        val statusLabel = localized(
            if (approved) "Tool approved" else "Tool denied",
            if (approved) "تمت الموافقة على الأداة" else "تم رفض الأداة",
        )
        var claimed = false
        _uiState.update { state ->
            claimed = false
            if (state.pendingConfirmation?.id != confirmationId || state.confirmingConfirmationId != null) {
                state
            } else {
                claimed = true
                state.copy(confirmingConfirmationId = confirmationId)
            }
        }
        if (!claimed) return
        viewModelScope.launch {
            try {
                api.confirmChat(confirmationId, approved)
                _uiState.update { state ->
                    if (state.pendingConfirmation?.id != confirmationId) state
                    else state.copy(
                        pendingConfirmation = null,
                        statusText = statusLabel,
                    )
                }
            } catch (e: Exception) {
                val statusCode = (e as? EthosApiException)?.statusCode
                val permanent = statusCode != null && statusCode in 400..499
                val message = if (permanent) {
                    when (statusCode) {
                        404, 409 -> localized("This confirmation is no longer active.", "لم يعد هذا التأكيد نشطًا.")
                        403 -> localized("You cannot approve this action for this session.", "لا يمكنك الموافقة على هذا الإجراء لهذه الجلسة.")
                        else -> localized("Could not send your decision", "تعذر إرسال قرارك")
                    }
                } else {
                    val base = localized("Could not send your decision", "تعذر إرسال قرارك")
                    val detail = e.message?.trim().orEmpty().take(160)
                    if (detail.isBlank()) base else "$base ($detail)"
                }
                _uiState.update { state ->
                    if (permanent) {
                        state.copy(
                            pendingConfirmation = if (state.pendingConfirmation?.id == confirmationId) null else state.pendingConfirmation,
                            toast = message,
                        )
                    } else {
                        state.copy(error = message, toast = message)
                    }
                }
            } finally {
                _uiState.update { state ->
                    if (state.confirmingConfirmationId == confirmationId) state.copy(confirmingConfirmationId = null) else state
                }
            }
        }
    }

    fun openTask(task: TaskSummary) {
        viewModelScope.launch {
            _uiState.update { it.copy(loading = true, error = null) }
            try {
                if (task.sessionId != _uiState.value.activeConversationId) {
                    if (_uiState.value.isStreaming) stopStreaming()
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
                        queuedMessages = emptyList(),
                        executionIntro = "",
                        executionDraft = "",
                        executionSteps = emptyList(),
                        livePreview = null,
                        chatArtifacts = emptyList(),
                        currentPlan = null,
                        pendingConfirmation = null,
                        confirmingConfirmationId = null,
                        loading = false,
                        isStreaming = false,
                        statusText = "",
                    )
                }
                reloadResumableTasks()
            } catch (e: Exception) {
                _uiState.update { it.copy(loading = false, toast = e.message ?: "Could not open task") }
            }
        }
    }

    fun openScheduledResult(sessionId: String, title: String) {
        if (sessionId.isBlank()) {
            showToast("No scheduled run result yet")
            return
        }
        openTask(TaskSummary(sessionId = sessionId, title = title.ifBlank { "Scheduled task" }))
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
                        queuedMessages = emptyList(),
                        executionIntro = "",
                        executionDraft = "",
                        executionSteps = emptyList(),
                        livePreview = null,
                        chatArtifacts = emptyList(),
                        currentPlan = null,
                        pendingConfirmation = null,
                        confirmingConfirmationId = null,
                        loading = false,
                        isStreaming = false,
                        statusText = "",
                        usage = null,
                        tokensText = "0",
                    )
                }
                reloadResumableTasks()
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

    private fun isArabicLanguage(language: String): Boolean {
        return language == "العربية" || language == "Arabic" || language == "ar"
    }

    private fun localized(english: String, arabic: String): String {
        return if (isArabicLanguage(_uiState.value.language)) arabic else english
    }

    private suspend fun loadCronJobs(): List<JsonObject> {
        val data = api.cron()
        return data.arr("jobs")?.mapNotNull { it as? JsonObject } ?: emptyList()
    }

    fun createScheduledTask(
        name: String,
        prompt: String,
        recurrence: String,
        time: String,
        weekday: Int = -1,
        neverEnds: Boolean = true,
        skipConfirmations: Boolean = false,
        intervalMinutes: Int = 60,
        project: String = "",
        runOption: String = "same",
        agent: String = "Ethos",
        sandbox: String = "auto",
    ) {
        if (prompt.trim().isBlank()) {
            showToast(localized("Please enter a prompt", "يرجى إدخال وصف للمهمة"))
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.createScheduledTask(
                    name = name.trim().ifBlank { "Scheduled task" },
                    prompt = prompt.trim(),
                    recurrence = recurrence,
                    time = time.ifBlank { "08:00" },
                    weekday = weekday,
                    timezone = java.util.TimeZone.getDefault().id,
                    neverEnds = neverEnds,
                    skipConfirmations = skipConfirmations,
                    intervalMinutes = intervalMinutes,
                    project = project,
                    runOption = runOption,
                    agent = agent,
                    sandbox = sandbox,
                )
                val jobs = loadCronJobs()
                _uiState.update {
                    it.copy(
                        cronJobs = jobs,
                        subLoading = false,
                        toast = localized("Scheduled task saved", "تم حفظ المهمة المجدولة"),
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: localized("Could not schedule task", "تعذر جدولة المهمة"),
                    )
                }
            }
        }
    }

    fun updateScheduledTask(
        job: JsonObject,
        name: String,
        prompt: String,
        recurrence: String,
        time: String,
        weekday: Int = -1,
        neverEnds: Boolean = true,
        skipConfirmations: Boolean = false,
        intervalMinutes: Int = 60,
        project: String = "",
        runOption: String = "same",
        agent: String = "Ethos",
        sandbox: String = "auto",
    ) {
        val jobId = job.str("job_id")
        if (jobId.isBlank() || prompt.trim().isBlank()) {
            showToast(localized("Please enter a prompt", "يرجى إدخال وصف للمهمة"))
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.updateScheduledTask(
                    jobId = jobId,
                    name = name.trim().ifBlank { job.str("name").ifBlank { "Scheduled task" } },
                    prompt = prompt.trim(),
                    recurrence = recurrence,
                    time = time.ifBlank { "08:00" },
                    weekday = weekday,
                    timezone = job.str("timezone").ifBlank { java.util.TimeZone.getDefault().id },
                    neverEnds = neverEnds,
                    skipConfirmations = skipConfirmations,
                    intervalMinutes = intervalMinutes,
                    project = project,
                    runOption = runOption,
                    agent = agent,
                    sandbox = sandbox,
                )
                val jobs = loadCronJobs()
                _uiState.update {
                    it.copy(
                        cronJobs = jobs,
                        subLoading = false,
                        toast = localized("Scheduled task updated", "تم تحديث المهمة المجدولة"),
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: localized("Could not update task", "تعذر تحديث المهمة"),
                    )
                }
            }
        }
    }

    fun toggleScheduledTask(job: JsonObject) {
        val jobId = job.str("job_id")
        if (jobId.isBlank()) return
        val enabling = !job.bool("enabled")
        viewModelScope.launch {
            try {
                api.toggleScheduledTask(jobId, enabling)
                val jobs = loadCronJobs()
                _uiState.update {
                    it.copy(
                        cronJobs = jobs,
                        toast = if (enabling) {
                            localized("Scheduled task enabled", "تم تفعيل المهمة المجدولة")
                        } else {
                            localized("Scheduled task paused", "تم إيقاف المهمة المجدولة مؤقتًا")
                        },
                    )
                }
            } catch (e: Exception) {
                showToast(e.message ?: localized("Could not update task", "تعذر تحديث المهمة"))
            }
        }
    }

    fun runScheduledTask(job: JsonObject) {
        val jobId = job.str("job_id")
        if (jobId.isBlank()) return
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.runScheduledTask(jobId)
                val jobs = loadCronJobs()
                _uiState.update {
                    it.copy(
                        cronJobs = jobs,
                        subLoading = false,
                        toast = localized("Scheduled task started", "تم بدء تشغيل المهمة المجدولة"),
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: localized("Could not run task", "تعذر تشغيل المهمة"),
                    )
                }
            }
        }
    }

    fun deleteScheduledTask(job: JsonObject) {
        val jobId = job.str("job_id")
        if (jobId.isBlank()) return
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.deleteScheduledTask(jobId)
                val jobs = loadCronJobs()
                _uiState.update {
                    it.copy(
                        cronJobs = jobs,
                        subLoading = false,
                        toast = localized("Scheduled task deleted", "تم حذف المهمة المجدولة"),
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: localized("Could not delete task", "تعذر حذف المهمة"),
                    )
                }
            }
        }
    }

    private fun parseMessages(history: JsonObject): List<ChatMessage> {
        return parseChatHistory(history)
    }

    fun goHomeFromChat() {
        if (_uiState.value.isStreaming) stopStreaming()
        _uiState.update { it.copy(screen = AppScreen.HOME, queuedMessages = emptyList()) }
        refreshHome()
    }

    fun updateComposerDraft(value: String) {
        _uiState.update { it.copy(composerDraft = value) }
    }

    fun stopSitePreview(previewId: String) {
        if (previewId.isBlank()) return
        viewModelScope.launch {
            try {
                api.stopPreview(previewId)
                _uiState.update { current ->
                    val updatedMessages = current.chatMessages.map { message ->
                        val updatedArtifacts = message.artifacts.map artifactMap@{ artifact ->
                            val site = artifact.obj("site") ?: return@artifactMap artifact
                            if (site.str("preview_id") != previewId) return@artifactMap artifact
                            val newSite = JsonObject(site.toMutableMap().apply { put("preview_stopped", JsonPrimitive(true)) })
                            JsonObject(artifact.toMutableMap().apply { put("site", newSite) })
                        }
                        message.copy(artifacts = updatedArtifacts)
                    }
                    current.copy(chatMessages = updatedMessages, toast = "Preview stopped")
                }
            } catch (error: Exception) {
                showToast(error.message ?: "Could not stop preview")
            }
        }
    }

    fun sendMessage(text: String) {
        val message = text.trim()
        if (message.isBlank()) return
        if (_uiState.value.isStreaming || activeRequestId != null || _uiState.value.queuedMessages.isNotEmpty()) {
            _uiState.update { it.copy(queuedMessages = it.queuedMessages + message, composerDraft = "", toast = "Message queued for after the current reply") }
            return
        }
        startMessage(message)
    }

    fun steerCurrentRun(text: String) {
        val instruction = text.trim()
        if (instruction.isBlank()) return
        val requestId = activeRequestId
        if (requestId == null || !_uiState.value.isStreaming) {
            sendMessage(instruction)
            return
        }
        // Keep the visible/history message identical to what the user typed. The
        // continuation already has the preceding conversation as model context.
        pendingSteerMessage = instruction
        stopStreaming()
    }

    private fun startMessage(
        message: String,
        resume: Boolean = false,
        resumeSessionId: String = "",
        displayMessage: String = message,
    ) {
        if ((message.isBlank() && !resume) || _uiState.value.isStreaming) return
        val requestId = UUID.randomUUID().toString()
        activeRequestId = requestId
        val userId = "user-${UUID.randomUUID()}"
        val assistantId = "assistant-$requestId"
        val startedAtMs = System.currentTimeMillis()
        val startStatus = if (resume) localized("Resuming task", "جارٍ استئناف المهمة") else "Thinking"

        _uiState.update { state ->
            val crossSessionResume = resume && (
                state.screen != AppScreen.CHAT ||
                    resumeSessionId.isBlank() ||
                    resumeSessionId != state.activeConversationId
            )
            val priorMessages = if (crossSessionResume) emptyList() else state.chatMessages
            state.copy(
                screen = if (resume) AppScreen.CHAT else state.screen,
                // Keep the server-confirmed active session until the `resumed` event
                // accepts the resume; a failed resume must not desync client/server ids.
                chatMessages = priorMessages + listOf(
                    ChatMessage(userId, "user", displayMessage),
                    ChatMessage(assistantId, "assistant", "", streaming = true, startedAtMs = startedAtMs),
                ),
                sessionMeta = if (crossSessionResume) null else state.sessionMeta,
                composerDraft = "",
                queuedMessages = state.queuedMessages,
                executionIntro = "",
                executionDraft = "",
                executionSteps = emptyList(),
                livePreview = null,
                chatArtifacts = emptyList(),
                currentPlan = null,
                pendingConfirmation = null,
                confirmingConfirmationId = null,
                isStreaming = true,
                statusText = startStatus,
                error = null,
            )
        }

        streamJob = viewModelScope.launch(Dispatchers.IO) {
            try {
                api.streamChat(message, requestId, resume = resume, resumeSessionId = resumeSessionId) { event ->
                    handleStreamEvent(event, assistantId)
                }
                val state = _uiState.value
                if (state.isStreaming && activeRequestId == requestId) {
                    _uiState.update { s ->
                        s.copy(
                            chatMessages = s.chatMessages.map {
                                if (it.id == assistantId && it.streaming) {
                                    finishChatMessage(
                                        it,
                                        "failed",
                                        it.content.ifBlank { "The server closed the response stream before sending a reply. Check the provider API key and server logs, then try again." },
                                    )
                                } else it
                            },
                            isStreaming = false,
                            statusText = "",
                            pendingConfirmation = null,
                            confirmingConfirmationId = null,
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
                    if (!resume && streamClosedEarly && currentReply.isBlank() && current.executionSteps.isEmpty()) {
                        val recovered = runCatching {
                            val saved = parseChatHistory(api.history())
                            val answer = saved.lastOrNull { it.role == "assistant" }
                            val userPrompt = saved.lastOrNull { it.role == "user" }
                            answer?.takeIf { userPrompt?.content == message }
                        }.getOrNull()
                        if (recovered?.content?.isNotBlank() == true) {
                            _uiState.update { state ->
                                state.copy(
                                    chatMessages = state.chatMessages.map { item ->
                                        if (item.id == assistantId) recovered.copy(id = assistantId, streaming = false, draft = "") else item
                                    },
                                    isStreaming = false,
                                    statusText = "Completed",
                                    toast = "Response restored from conversation history",
                                    pendingConfirmation = null,
                                    confirmingConfirmationId = null,
                                )
                            }
                        }
                    }
                    _uiState.update { s ->
                        s.copy(
                            chatMessages = s.chatMessages.map {
                                if (it.id == assistantId) {
                                    finishChatMessage(
                                        it,
                                        "failed",
                                        if (it.content.isBlank()) "Request failed: ${e.message ?: "Unknown error"}" else it.content,
                                    )
                                } else it
                            },
                            isStreaming = false,
                            statusText = "",
                            pendingConfirmation = null,
                            confirmingConfirmationId = null,
                        )
                    }
                }
            } finally {
                if (activeRequestId == requestId) {
                    activeRequestId = null
                    if (_uiState.value.pendingConfirmation != null || _uiState.value.confirmingConfirmationId != null) {
                        _uiState.update { it.copy(pendingConfirmation = null, confirmingConfirmationId = null) }
                    }
                }
                viewModelScope.launch { reloadResumableTasks() }
                viewModelScope.launch {
                    if (!_uiState.value.isStreaming) {
                        val steer = pendingSteerMessage
                        if (steer != null) {
                            pendingSteerMessage = null
                            startMessage(steer)
                        } else {
                            val next = _uiState.value.queuedMessages.firstOrNull()
                            if (next != null) {
                                _uiState.update { it.copy(queuedMessages = it.queuedMessages.drop(1)) }
                                startMessage(next)
                            }
                        }
                    }
                }
            }
        }
    }

    fun removeQueuedMessage(index: Int) {
        _uiState.update { state -> state.copy(queuedMessages = state.queuedMessages.filterIndexed { i, _ -> i != index }) }
    }

    fun updateQueuedMessage(index: Int, value: String) {
        _uiState.update { state ->
            state.copy(queuedMessages = state.queuedMessages.mapIndexed { i, queued -> if (i == index) value else queued })
        }
    }

    private fun handleStreamEvent(event: JsonObject, assistantId: String) = handleReducedStreamEvent(event, assistantId)

    private fun remainingStepsText(remaining: Int): String {
        if (isArabicLanguage(_uiState.value.language)) {
            return when (remaining) {
                1 -> "خطوة واحدة متبقية"
                2 -> "خطوتان متبقيتان"
                in 3..10 -> "$remaining خطوات متبقية"
                else -> "$remaining خطوة متبقية"
            }
        }
        return "$remaining step${if (remaining == 1) "" else "s"} remaining"
    }

    private fun hydrateResumedPlan(sessionId: String) {
        val sid = sessionId.trim()
        if (sid.isBlank()) return
        viewModelScope.launch(Dispatchers.IO) {
            val fetched = runCatching { api.plan() }.getOrNull() ?: return@launch
            val nested = fetched.obj("plan")
            val plan = if (nested != null && fetched.arr("steps") == null) nested else fetched
            val hasPlan = (plan.arr("steps")?.isNotEmpty() == true) || plan.str("goal").isNotBlank()
            _uiState.update { state ->
                if (state.activeConversationId != sid) state
                else state.copy(currentPlan = if (hasPlan) plan else null)
            }
        }
    }

    private fun handleReducedStreamEvent(event: JsonObject, assistantId: String) {
        val sessionTitle = event.str("session_title")
        // Server wraps autonomy events as {"plan": payload} and emits plan_created/
        // plan_updated/plan_replanned internally; accept both wrapper and raw event keys.
        val planPayload = event.obj("plan")
            ?: event.obj("plan_created")
            ?: event.obj("plan_updated")
            ?: event.obj("plan_replanned")
        val planIncompletePayload = event.obj("plan_incomplete")
        val reviewStartedPayload = event.obj("self_review_started")
        val reviewCompletedPayload = event.obj("self_review_completed")
        val confirmationPayload = event.obj("confirmation_required")
        val resolvedPayload = event.obj("confirmation_resolved")
        val timeoutPayload = event.obj("confirmation_timeout")
        val resumedPayload = event.obj("resumed")
        val arabic = isArabicLanguage(_uiState.value.language)
        val incompleteText = planIncompletePayload?.let { payload ->
            val remaining = payload.int("remaining").let { count ->
                if (count > 0) count else payload.arr("steps")?.size ?: 0
            }
            val remainingLabel = remainingStepsText(remaining)
            if (arabic) "الخطة غير مكتملة: $remainingLabel"
            else "Plan incomplete: $remainingLabel"
        }
        val resumedToast = resumedPayload?.let { payload ->
            val forked = payload.bool("forked")
            val remaining = payload.int("remaining_steps")
            val headline = when {
                arabic && forked -> "تم استئناف المهمة في فرع جديد"
                arabic -> "تم استئناف المهمة من حيث توقفت"
                forked -> "Task resumed in a new branch"
                else -> "Task resumed in place"
            }
            if (remaining > 0) "$headline · ${remainingStepsText(remaining)}" else headline
        }
        val reviewText = when {
            reviewStartedPayload != null -> {
                val round = reviewStartedPayload.int("round")
                val suffix = if (round > 0) " $round" else ""
                if (arabic) "بدأت المراجعة الذاتية$suffix…" else "Self-review started$suffix…"
            }
            reviewCompletedPayload != null -> {
                val round = reviewCompletedPayload.int("round")
                val suffix = if (round > 0) " $round" else ""
                val outcome = when {
                    reviewCompletedPayload.str("error").isNotBlank() ->
                        if (arabic) "تعذّرت المراجعة الذاتية" else "Self-review unavailable"
                    reviewCompletedPayload.bool("passed") ->
                        if (arabic) "نجحت المراجعة الذاتية" else "Self-review passed"
                    else -> if (arabic) "وجدت المراجعة الذاتية ملاحظات" else "Self-review found issues"
                }
                if (arabic) "اكتملت المراجعة الذاتية$suffix: $outcome" else "Self-review completed$suffix: $outcome"
            }
            else -> null
        }

        _uiState.update { state ->
            val current = state.chatMessages.firstOrNull { it.id == assistantId }
            val reduced = current?.let { reduceChatEvent(it, event) }
            val messages = if (reduced == null) state.chatMessages
            else state.chatMessages.map { if (it.id == assistantId) reduced else it }
            val steps = reduced?.timeline?.mapNotNull { it.step } ?: state.executionSteps
            val preview = reduced?.timeline?.lastOrNull { it.preview != null }?.preview ?: state.livePreview
            val intro = reduced?.timeline?.filter { it.type == "intro" }?.joinToString("\n\n") { it.text } ?: state.executionIntro
            val note = reduced?.timeline?.lastOrNull { it.type == "progress_note" }?.text.orEmpty()
            val status = reviewText ?: incompleteText ?: reduced?.status?.ifBlank { state.statusText } ?: state.statusText

            var pending = state.pendingConfirmation
            if (confirmationPayload != null) {
                val id = confirmationPayload.str("id").trim()
                if (id.isNotBlank()) {
                    pending = PendingConfirmation(
                        id = id,
                        tool = confirmationPayload.str("tool"),
                        reason = confirmationPayload.str("reason"),
                        argumentsSummary = confirmationArgumentsSummary(confirmationPayload["arguments"]),
                    )
                }
            }
            val resolvedId = (resolvedPayload ?: timeoutPayload)?.str("id").orEmpty()
            if (resolvedPayload != null || timeoutPayload != null) {
                if (resolvedId.isBlank() || resolvedId == pending?.id) pending = null
            }

            var plan = state.currentPlan
            if (planPayload != null) {
                val nested = planPayload.obj("plan")
                plan = if (nested != null && planPayload.arr("steps") == null) nested else planPayload
            }
            if (resumedPayload != null && planPayload == null) {
                // The resume event precedes plan replay; drop the previous session's
                // plan immediately and re-hydrate it from /api/plan below.
                plan = null
            }

            var activeConversationId = state.activeConversationId
            var resumable = state.resumableTasks
            var toast = reviewText ?: incompleteText ?: state.toast
            if (resumedPayload != null) {
                val resumedSid = resumedPayload.str("session_id").ifBlank { resumedPayload.str("checkpoint_session_id") }
                if (resumedSid.isNotBlank()) activeConversationId = resumedSid
                if (!resumedPayload.bool("forked")) {
                    val ids = setOf(resumedPayload.str("session_id"), resumedPayload.str("checkpoint_session_id"))
                        .filter { it.isNotBlank() }
                    resumable = resumable.filterNot { it.sessionId in ids }
                }
                if (resumedToast != null) toast = resumedToast
            }

            var tasks = state.tasks
            var meta = state.sessionMeta
            if (sessionTitle.isNotBlank()) {
                tasks = tasks.map { if (it.sessionId == state.activeConversationId) it.copy(title = sessionTitle) else it }
                meta = JsonObject((meta?.toMutableMap() ?: mutableMapOf()).apply { put("title", JsonPrimitive(sessionTitle)) })
            }
            state.copy(
                chatMessages = messages,
                sessionMeta = meta,
                isStreaming = reduced?.streaming ?: state.isStreaming,
                statusText = status,
                tasks = tasks,
                executionIntro = intro,
                executionDraft = reduced?.draft?.ifBlank { note } ?: state.executionDraft,
                executionSteps = steps,
                livePreview = preview,
                chatArtifacts = reduced?.artifacts ?: state.chatArtifacts,
                currentPlan = plan,
                pendingConfirmation = pending,
                resumableTasks = resumable,
                activeConversationId = activeConversationId,
                toast = toast,
            )
        }
        resumedPayload?.let { payload ->
            val resumedSid = payload.str("session_id").ifBlank { payload.str("checkpoint_session_id") }
            if (resumedSid.isNotBlank()) {
                if (resumedSid != settings.conversationId()) settings.setConversationId(resumedSid)
                hydrateResumedPlan(resumedSid)
            }
        }
    }

    private fun confirmationArgumentsSummary(arguments: JsonElement?): String = when (arguments) {
        null -> ""
        is JsonPrimitive -> arguments.contentOrNull.orEmpty()
        is JsonObject, is JsonArray -> arguments.toString()
        else -> arguments.toString()
    }.take(500)

    private fun executionLabel(tool: String, args: JsonObject?): String {
        val labels = mapOf(
            "write_workspace_file" to "Write file", "read_workspace_file" to "Read file",
            "run_linux_command" to "Run command", "run_python_code" to "Run Python",
            "webapp_publish" to "Publish preview", "webapp_verify" to "Verify site",
            "verify_work" to "Verify work",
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
                    if (it.id == "assistant-$requestId" && it.streaming) {
                        finishChatMessage(it, "stopped", "تم إيقاف المهمة.")
                    } else it
                },
                isStreaming = false,
                statusText = "Stopped",
                pendingConfirmation = null,
                confirmingConfirmationId = null,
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
                    queuedMessages = emptyList(),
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
                    queuedMessages = emptyList(),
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
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val current = runCatching { api.modelSettings() }.getOrNull()
                val provider = current?.str("provider")?.ifBlank { _uiState.value.modelProvider }
                    ?: _uiState.value.modelProvider
                val model = current?.str("model")?.ifBlank { _uiState.value.modelId }
                    ?: _uiState.value.modelId
                val selection = ModelPresetPolicy.selection(mode, provider, model)
                api.updateModelSettings(
                    provider = selection.provider,
                    model = selection.model,
                    enableReflection = selection.enableReflection,
                    enableCache = selection.enableCache,
                    reinitLlm = true,
                )
                _uiState.update {
                    it.copy(
                        modelProvider = selection.provider,
                        modelId = selection.model,
                        modelLabel = selection.label,
                        subLoading = false,
                        toast = "Switched to ${selection.label}",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not change model",
                    )
                }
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
                _uiState.update {
                    it.copy(
                        modelLabel = label,
                        modelProvider = provider.trim().lowercase(),
                        modelId = model,
                        modelBaseUrl = normalizedBaseUrl,
                        loading = false,
                        toast = "Connected to $label",
                    )
                }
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
        if (appearance !in setOf("system", "light", "dark")) return
        settings.saveAppearanceSelection(appearance)
        _uiState.update { it.copy(appearance = appearance) }
        syncPreferences(showFailureToast = true)
    }

    fun updateLanguage(language: String) {
        if (language.isBlank()) return
        settings.saveLanguageSelection(language)
        _uiState.update { it.copy(language = language) }
        syncPreferences(showFailureToast = true)
    }

    /**
     * Pushes local language/appearance choices to the server.
     *
     * Local storage stays the source of truth for the UI. Pending values are
     * retried on later profile refreshes; concurrent updates are serialized so
     * an older request cannot clear a newer selection.
     */
    private fun syncPreferences(showFailureToast: Boolean = false) {
        viewModelScope.launch(Dispatchers.IO) {
            preferenceSyncMutex.withLock {
                while (true) {
                    val language = settings.language.takeIf { settings.languageSyncPending }
                    val appearance = settings.appearance.takeIf { settings.appearanceSyncPending }
                    if (language == null && appearance == null) break
                    val result = runCatching {
                        api.updateProfileState(
                            buildJsonObject {
                                put(
                                    "preferences",
                                    buildJsonObject {
                                        if (language != null) put("language", language)
                                        if (appearance != null) put("appearance", appearance)
                                    },
                                )
                            },
                        )
                    }
                    if (result.isFailure) {
                        if (showFailureToast) {
                            val arabic = _uiState.value.language.let {
                                it == "العربية" || it == "Arabic" || it == "ar"
                            }
                            val message = if (arabic) {
                                "تم حفظ الإعدادات على الجهاز، لكن تعذرت مزامنتها مع الخادم."
                            } else {
                                "Settings saved on this device; sync failed: " +
                                    (result.exceptionOrNull()?.message ?: "server unavailable")
                            }
                            _uiState.update { it.copy(toast = message) }
                        }
                        break
                    }
                    if (language != null) settings.markLanguageSynced(language)
                    if (appearance != null) settings.markAppearanceSynced(appearance)
                }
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

    fun updateProfileEmail(email: String, currentPassword: String) {
        val clean = email.trim()
        if (clean.isBlank()) {
            showToast("Email is required")
            return
        }
        if (currentPassword.isBlank()) {
            showToast("Current password is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val result = api.updateAccount(email = clean, currentPassword = currentPassword)
                val updatedEmail = result.obj("account")?.str("email").orEmpty().ifBlank { clean }
                val profile = api.profileState()
                settings.userEmail = updatedEmail
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        userEmail = updatedEmail,
                        profileEmail = updatedEmail,
                        toast = "Email updated",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not update account",
                    )
                }
            }
        }
    }

    fun updatePassword(currentPassword: String, newPassword: String) {
        if (currentPassword.isBlank()) {
            showToast("Current password is required")
            return
        }
        if (newPassword.length < 6) {
            showToast("Password must be at least 6 characters")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.updateAccount(newPassword = newPassword, currentPassword = currentPassword)
                _uiState.update { it.copy(subLoading = false, toast = "Password updated") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not update password",
                    )
                }
            }
        }
    }

    fun loadAdminBilling(token: String) {
        val clean = token.trim()
        if (clean.isBlank()) {
            _uiState.update {
                it.copy(
                    adminToken = "",
                    adminData = null,
                    subLoading = false,
                    subError = "Admin token is required",
                )
            }
            return
        }
        _uiState.update { it.copy(adminToken = clean, subLoading = true, subError = null) }
        viewModelScope.launch {
            try {
                val data = api.adminOverview(clean)
                _uiState.update {
                    it.copy(adminData = data, subLoading = false, subError = null)
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        adminData = null,
                        subLoading = false,
                        subError = e.message ?: "Admin access required.",
                    )
                }
            }
        }
    }

    fun setAccountPlan(accountId: String, plan: String) {
        val token = _uiState.value.adminToken.trim()
        if (token.isBlank()) {
            _uiState.update {
                it.copy(subError = "Admin token is required", toast = "Admin token is required")
            }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val result = api.adminSetPlan(token, accountId, plan)
                val updated = result.obj("account")
                if (updated != null && updated.str("user_id") == _uiState.value.userId) {
                    val updatedPlan = updated.str("plan").ifBlank { plan }
                    settings.userPlan = updatedPlan
                    _uiState.update { it.copy(userPlan = updatedPlan) }
                }
                val data = api.adminOverview(token)
                _uiState.update {
                    it.copy(
                        adminData = data,
                        subLoading = false,
                        subError = null,
                        toast = "Plan updated",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not update plan",
                    )
                }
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
        saveProfilePatch(patch, localized("Knowledge added", "تمت إضافة المعرفة"))
    }

    fun editKnowledgeItem(index: Int, title: String, content: String) {
        if (content.trim().isBlank()) {
            showToast("Content is required")
            return
        }
        val knowledge = _uiState.value.profileState?.obj("knowledge")
        val items = (knowledge?.arr("items") ?: JsonArray(emptyList())).mapIndexed { i, element ->
            if (i == index && element is JsonObject) {
                JsonObject(element.toMutableMap().apply {
                    put("title", JsonPrimitive(title.trim().ifBlank { "Note" }))
                    put("content", JsonPrimitive(content.trim()))
                })
            } else element
        }
        saveProfilePatch(buildJsonObject {
            put("knowledge", buildJsonObject {
                put("enabled", knowledge?.bool("enabled") ?: true)
                put("items", JsonArray(items))
            })
        }, localized("Knowledge updated", "تم تحديث المعرفة"))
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
        saveProfilePatch(patch, localized("Knowledge deleted", "تم حذف المعرفة"))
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

    fun searchKnowledge(query: String) {
        if (query.trim().isBlank()) {
            _uiState.update { it.copy(knowledgeSearchResults = emptyList()) }
            return
        }
        viewModelScope.launch {
            try {
                val data = api.searchKnowledge(query.trim())
                val results = data.arr("results")?.mapNotNull { it as? JsonObject } ?: emptyList()
                _uiState.update { it.copy(knowledgeSearchResults = results) }
            } catch (e: Exception) { showToast(e.message ?: localized("Could not search knowledge", "تعذر البحث في المعرفة")) }
        }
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

    fun copyShareLink() {
        viewModelScope.launch {
            try {
                var share = api.shareState()
                if (share.str("share_mode") != "public" || share.str("share_token").isBlank()) {
                    share = api.setShareMode("public")
                }
                val token = share.str("share_token")
                if (token.isBlank()) throw IllegalStateException("Could not create share link")
                val base = if (_uiState.value.serverMode == "local") {
                    "http://127.0.0.1:18180"
                } else {
                    _uiState.value.remoteUrl.trimEnd('/')
                }
                val link = "$base/?share=$token"
                val clip = getApplication<Application>().getSystemService(android.content.Context.CLIPBOARD_SERVICE)
                    as? android.content.ClipboardManager
                clip?.setPrimaryClip(android.content.ClipData.newPlainText("Ethos public share link", link))
                _uiState.update { it.copy(toast = "Public read-only link copied") }
            } catch (e: Exception) {
                _uiState.update { it.copy(toast = e.message ?: "Could not copy share link") }
            }
        }
    }

    fun configureEmail(
        address: String,
        password: String,
        smtpHost: String,
        smtpPort: Int,
        imapHost: String,
        imapPort: Int,
    ) {
        val cleanAddress = address.trim()
        val smtp = smtpHost.trim()
        val imap = imapHost.trim()
        if (cleanAddress.isBlank()) {
            showToast("Email address is required")
            return
        }
        if (smtp.isBlank() && imap.isBlank()) {
            showToast("SMTP or IMAP host is required")
            return
        }
        val existingPassword = _uiState.value.profileState?.obj("email_agent")?.bool("has_password") == true
        if (password.isBlank() && !existingPassword) {
            showToast("App password is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val patch = buildJsonObject {
                    put("email_agent", buildJsonObject {
                        put("configured", true)
                        put("address", cleanAddress)
                        put("smtp_host", smtp)
                        put("smtp_port", smtpPort)
                        put("imap_host", imap)
                        put("imap_port", imapPort)
                        if (password.isNotBlank()) put("password", password)
                    })
                }
                api.updateProfileState(patch)
                val profile = api.profileState()
                applyProfile(profile, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = "SMTP/IMAP saved") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not save email settings",
                    )
                }
            }
        }
    }

    fun sendEmail(to: String, subject: String, body: String) {
        val recipient = to.trim()
        if (recipient.isBlank()) {
            showToast("Recipient email is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.sendEmail(recipient, subject.trim(), body)
                if (!res.bool("ok")) {
                    throw IllegalStateException(res.str("error").ifBlank { "Failed to send email" })
                }
                _uiState.update { it.copy(subLoading = false, toast = "Email sent to $recipient") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Failed to send email",
                    )
                }
            }
        }
    }

    fun syncEmail() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.syncEmail()
                if (!res.bool("ok")) {
                    throw IllegalStateException(res.str("error").ifBlank { "IMAP sync failed" })
                }
                val profile = api.profileState()
                applyProfile(profile, _uiState.value.usage, null)
                val count = res.arr("messages")?.size ?: 0
                _uiState.update { it.copy(subLoading = false, toast = "Synced $count messages") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "IMAP sync failed",
                    )
                }
            }
        }
    }

    fun scanPhoneDevices() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val info = api.phoneDevices()
                val count = info.arr("devices")?.size ?: 0
                _uiState.update {
                    it.copy(
                        phoneInfo = info,
                        subLoading = false,
                        toast = if (info.bool("adb_installed")) "Found $count device(s)" else "ADB is not installed on the server",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not scan ADB devices",
                    )
                }
            }
        }
    }

    fun runPhoneCommand(serial: String, command: String) {
        val cleanSerial = serial.trim()
        val cleanCommand = command.trim()
        if (cleanSerial.isBlank()) {
            showToast("Device serial is required")
            return
        }
        if (cleanCommand.isBlank()) {
            showToast("Command is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.phoneCommand(cleanSerial, cleanCommand)
                val ok = res.bool("ok")
                val output = buildString {
                    val stdout = res.str("stdout").trimEnd()
                    val stderr = res.str("stderr").trimEnd()
                    val error = res.str("error")
                    if (stdout.isNotBlank()) append(stdout)
                    if (stderr.isNotBlank()) {
                        if (isNotEmpty()) append("\n")
                        append(stderr)
                    }
                    if (error.isNotBlank()) {
                        if (isNotEmpty()) append("\n")
                        append(error)
                    }
                    if (isEmpty()) append(if (ok) "Command finished with no output." else "Command failed.")
                }
                _uiState.update {
                    it.copy(
                        phoneCommandOutput = output,
                        subLoading = false,
                        toast = if (ok) "Command executed" else "Command failed",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not run command",
                    )
                }
            }
        }
    }

    fun saveIntegrations(slackWebhook: String, telegramToken: String, cueWebhook: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val current = _uiState.value.profileState?.obj("integrations")
                val existingSlack = current?.obj("slack")
                val existingCue = current?.obj("cue_apps")
                val slackValue = slackWebhook.trim()
                val telegramValue = telegramToken.trim()
                val cueValue = cueWebhook.trim()
                val patch = buildJsonObject {
                    put("integrations", buildJsonObject {
                        current?.get("log")?.let { put("log", it) }
                        put("slack", buildJsonObject {
                            existingSlack?.forEach { (key, value) ->
                                if (key != "connected" && key != "webhook") put(key, value)
                            }
                            put("connected", slackValue.isNotBlank())
                            put("webhook", slackValue)
                        })
                        put("cue_apps", buildJsonObject {
                            existingCue?.forEach { (key, value) ->
                                if (key != "webhook" && key != "telegram_token" && key != "telegram") put(key, value)
                            }
                            put("webhook", cueValue)
                            put("telegram_token", telegramValue)
                            put("telegram", telegramValue.isNotBlank())
                        })
                    })
                }
                val updated = api.updateProfileState(patch)
                applyProfile(updated, _uiState.value.usage, null)
                _uiState.update { it.copy(subLoading = false, toast = "Integrations saved") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Could not save integrations",
                    )
                }
            }
        }
    }

    fun sendIntegrationTest(platform: String, text: String, target: String = "", chatId: String = "") {
        val cleanPlatform = platform.trim().ifBlank { "Slack" }
        val cleanText = text.trim()
        if (cleanText.isBlank()) {
            showToast("Message text is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.sendIntegration(
                    platform = cleanPlatform,
                    text = cleanText,
                    target = target.trim(),
                    chatId = chatId.trim(),
                )
                if (!res.bool("ok")) {
                    throw IllegalStateException(res.str("error").ifBlank { "Integration send failed" })
                }
                _uiState.update { it.copy(subLoading = false, toast = "Test message sent to $cleanPlatform") }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        subLoading = false,
                        subError = e.message,
                        toast = e.message ?: "Integration send failed",
                    )
                }
            }
        }
    }

    fun createTaskFromTemplate(prompt: String) {
        val draft = prompt.trim()
        if (draft.isBlank()) {
            showToast("Template prompt is empty")
            return
        }
        startNewTaskWithDraft(draft, "Template loaded")
    }

    private fun startNewTaskWithDraft(draft: String, message: String) {
        viewModelScope.launch {
            try {
                val result = api.newSession()
                val sid = result.str("session_id")
                if (sid.isNotBlank()) settings.setConversationId(sid)
                val meta = runCatching { api.sessionMeta() }.getOrNull()
                _uiState.update {
                    it.copy(
                        screen = AppScreen.CHAT,
                        activeConversationId = sid,
                        chatMessages = emptyList(),
                        sessionMeta = meta,
                        composerDraft = draft,
                        isStreaming = false,
                        currentPlan = null,
                        pendingConfirmation = null,
                        confirmingConfirmationId = null,
                        executionSteps = emptyList(),
                        livePreview = null,
                        chatArtifacts = emptyList(),
                        queuedMessages = emptyList(),
                        toast = message,
                    )
                }
            } catch (e: Exception) {
                showToast(e.message ?: "Could not start a new task")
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
        val data = api.hubConnectors()
        val list = ConnectorHubModel.parseConfigured(data)
        _uiState.update { it.copy(connectors = list, subLoading = false, subError = null) }
    }

    fun toggleConnector(id: String, enabled: Boolean) {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageHubConnector("toggle_connector", connectorId = id, enabled = enabled)
                reloadConnectors()
                _uiState.update { it.copy(toast = if (enabled) "Connector enabled" else "Connector disabled") }
            } catch (e: Exception) {
                _uiState.update { it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not update connector") }
            }
        }
    }

    fun addConnector(provider: String, name: String, endpointUrl: String, apiKey: String) {
        if (name.trim().isBlank()) {
            showToast("Connection name is required")
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                api.manageHubConnector(
                    "register_connector",
                    provider = provider.trim().ifBlank { "custom" },
                    name = name.trim(),
                    endpointUrl = endpointUrl.trim(),
                    apiKey = apiKey.trim(),
                )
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

    fun provisionCloudComputer() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.manageSandbox("provision")
                if (res.bool("ok") == false) {
                    throw IllegalStateException(res.str("error").ifBlank { "Could not provision cloud computer" })
                }
                val sandboxes = api.sandboxes()
                _uiState.update {
                    it.copy(
                        cloudComputers = CloudComputerModel.parse(sandboxes),
                        subLoading = false,
                        toast = "Cloud computer ready (${res.str("mode").ifBlank { "sandbox" }})",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not provision cloud computer")
                }
            }
        }
    }

    fun destroyCloudComputer() {
        viewModelScope.launch {
            _uiState.update { it.copy(subLoading = true, subError = null) }
            try {
                val res = api.manageSandbox("destroy")
                val sandboxes = api.sandboxes()
                _uiState.update {
                    it.copy(
                        cloudComputers = CloudComputerModel.parse(sandboxes),
                        subLoading = false,
                        toast = if (res.bool("destroyed") == true) "Cloud computer removed" else "No cloud computer to remove",
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(subLoading = false, subError = e.message, toast = e.message ?: "Could not destroy cloud computer")
                }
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
