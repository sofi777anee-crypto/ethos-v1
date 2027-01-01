package ai.ethos.agent.data

import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.CookieJar
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

class EthosApiException(message: String, val statusCode: Int? = null) : Exception(message)

fun JsonObject.str(key: String): String = (this[key] as? JsonPrimitive)?.contentOrNull ?: ""
fun JsonObject.int(key: String): Int = (this[key] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 0
fun JsonObject.long(key: String): Long = (this[key] as? JsonPrimitive)?.contentOrNull?.toLongOrNull() ?: 0L
fun JsonObject.bool(key: String): Boolean = (this[key] as? JsonPrimitive)?.booleanOrNull ?: false
fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject
fun JsonObject.arr(key: String): JsonArray? = this[key] as? JsonArray

class EthosApi(
    private val settings: EthosSettings,
    cookieJar: CookieJar,
) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    private val client: OkHttpClient = OkHttpClient.Builder()
        .cookieJar(cookieJar)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(90, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    private val streamClient: OkHttpClient = client.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    private fun baseUrl(): String = ServerUrlPolicy.normalize(settings.baseUrl()).orEmpty()

    private fun endpoint(path: String): String {
        val base = baseUrl()
        if (base.isBlank()) {
            throw EthosApiException("No valid server configured (HTTPS is required for remote servers)")
        }
        return base + path
    }

    private fun segment(value: String): String =
        java.net.URLEncoder.encode(value, "UTF-8").replace("+", "%20")

    private fun requestBuilder(path: String): Request.Builder {
        val builder = Request.Builder()
            .url(endpoint(path))
            .header("Accept", "application/json")
            .header("User-Agent", "EthosAgent-Android/${ai.ethos.agent.BuildConfig.VERSION_NAME}")
        val conversationId = settings.conversationId()
        if (conversationId.isNotBlank() && path.startsWith("/api/")) {
            builder.header("X-Conversation-ID", conversationId)
        }
        return builder
    }

    private fun parseJson(text: String): JsonElement? =
        runCatching { json.parseToJsonElement(text) }.getOrNull()

    private fun errorFrom(text: String, code: Int): String {
        val parsed = parseJson(text) as? JsonObject
        val message = parsed?.str("error").orEmpty().ifBlank { parsed?.str("message").orEmpty() }
        return message.ifBlank { "HTTP $code" }
    }

    private fun executeJson(
        method: String,
        path: String,
        body: JsonElement? = null,
        headers: Map<String, String> = emptyMap(),
    ): JsonObject {
        val builder = requestBuilder(path)
        headers.forEach { (key, value) -> builder.header(key, value) }
        val requestBody = when {
            body != null -> body.toString().toRequestBody(jsonMedia)
            method == "POST" || method == "PUT" || method == "PATCH" -> "{}".toRequestBody(jsonMedia)
            else -> null
        }
        if (method == "GET") builder.get() else builder.method(method, requestBody)

        client.newCall(builder.build()).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw EthosApiException(errorFrom(text, response.code), response.code)
            }
            if (text.isBlank()) return buildJsonObject { }
            return (parseJson(text) as? JsonObject) ?: buildJsonObject { }
        }
    }

    suspend fun healthz(): Boolean = withContext(Dispatchers.IO) {
        try {
            val base = baseUrl()
            if (base.isBlank()) return@withContext false
            val url = (base + "/healthz").toHttpUrlOrNull() ?: return@withContext false
            val quickClient = client.newBuilder()
                .callTimeout(10, TimeUnit.SECONDS)
                .readTimeout(10, TimeUnit.SECONDS)
                .build()
            quickClient.newCall(Request.Builder().url(url).get().build()).execute().use { it.isSuccessful }
        } catch (_: Exception) {
            false
        }
    }

    suspend fun healthzInfo(): JsonObject = withContext(Dispatchers.IO) {
        try {
            val base = baseUrl()
            if (base.isBlank()) return@withContext buildJsonObject { }
            executeJson("GET", "/healthz")
        } catch (_: Exception) {
            buildJsonObject { }
        }
    }

    suspend fun authMe(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/auth/me")
    }

    suspend fun login(email: String, password: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/auth/login",
            buildJsonObject {
                put("email", email)
                put("password", password)
            },
        )
    }

    suspend fun register(email: String, password: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/auth/register",
            buildJsonObject {
                put("email", email)
                put("password", password)
                put("plan", "free")
            },
        )
    }

    suspend fun logout(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/auth/logout", buildJsonObject { })
    }

    suspend fun deleteAccount(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/account/delete", buildJsonObject { })
    }

    suspend fun profileState(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/profile/state")
    }

    suspend fun searchKnowledge(query: String): JsonObject = withContext(Dispatchers.IO) {
        val encoded = java.net.URLEncoder.encode(query, "UTF-8")
        executeJson("GET", "/api/knowledge/search?q=$encoded")
    }

    suspend fun updateProfileState(patch: JsonObject): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/profile/state", patch)
    }

    suspend fun templates(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/templates")
    }

    suspend fun shareState(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/session/share")
    }

    suspend fun setShareMode(mode: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/session/share", buildJsonObject { put("mode", mode) })
    }

    suspend fun phoneDevices(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/phone/devices")
    }

    suspend fun phoneCommand(serial: String, command: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/phone/command",
            buildJsonObject {
                put("serial", serial)
                put("command", command)
            },
        )
    }

    suspend fun sendEmail(to: String, subject: String, body: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/email/send",
            buildJsonObject {
                put("to", to)
                put("subject", subject)
                put("body", body)
            },
        )
    }

    suspend fun syncEmail(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/email/sync", buildJsonObject { })
    }

    suspend fun sendIntegration(
        platform: String,
        text: String,
        target: String = "",
        chatId: String = "",
        channel: String = "",
    ): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/integrations/send",
            buildJsonObject {
                put("platform", platform)
                put("text", text)
                if (target.isNotBlank()) put("target", target)
                if (chatId.isNotBlank()) put("chat_id", chatId)
                if (channel.isNotBlank()) put("channel", channel)
            },
        )
    }

    suspend fun updateAccount(
        name: String? = null,
        email: String? = null,
        newPassword: String? = null,
        currentPassword: String? = null,
    ): JsonObject =
        withContext(Dispatchers.IO) {
            val body = buildJsonObject {
                if (name != null) put("name", name)
                if (email != null) put("email", email)
                if (newPassword != null) put("new_password", newPassword)
                if (currentPassword != null) put("current_password", currentPassword)
            }
            executeJson("POST", "/api/account/update", body)
        }

    suspend fun adminOverview(adminToken: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "GET",
            "/api/admin/overview",
            headers = mapOf("X-Admin-Token" to adminToken),
        )
    }

    suspend fun adminSetPlan(adminToken: String, accountId: String, plan: String): JsonObject =
        withContext(Dispatchers.IO) {
            executeJson(
                "POST",
                "/api/admin/billing",
                buildJsonObject {
                    put("action", "set_plan")
                    put("account_id", accountId)
                    put("plan", plan)
                },
                headers = mapOf("X-Admin-Token" to adminToken),
            )
        }

    suspend fun skills(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/skills")
    }

    suspend fun manageSkill(
        action: String,
        name: String,
        description: String = "",
        enabled: Boolean = true,
    ): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            put("name", name)
            if (action == "create") {
                put("description", description)
                put("category", "Personal")
            }
            if (action == "toggle") put("enabled", enabled)
        }
        executeJson("POST", "/api/skills/manage", body)
    }

    suspend fun hubConnectors(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/hub/connectors")
    }

    suspend fun manageHubConnector(
        action: String,
        connectorId: String = "",
        provider: String = "",
        name: String = "",
        endpointUrl: String = "",
        apiKey: String = "",
        enabled: Boolean = true,
    ): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            if (connectorId.isNotBlank()) put("connector_id", connectorId)
            if (provider.isNotBlank()) put("provider", provider)
            if (name.isNotBlank()) put("name", name)
            if (endpointUrl.isNotBlank()) put("endpoint_url", endpointUrl)
            if (apiKey.isNotBlank()) put("api_key", apiKey)
            if (action == "toggle_connector") put("enabled", enabled)
        }
        executeJson("POST", "/api/hub/connectors", body)
    }

    suspend fun projects(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/projects")
    }

    suspend fun manageProject(
        action: String,
        projectId: String = "",
        name: String = "",
        instructions: String? = null,
        targetSessionId: String = "",
    ): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/projects",
            buildJsonObject {
                put("action", action)
                put("project_id", projectId)
                if (name.isNotBlank()) put("name", name)
                if (instructions != null) put("instructions", instructions)
                if (targetSessionId.isNotBlank()) put("target_session_id", targetSessionId)
            },
        )
    }

    suspend fun projectMemory(projectId: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/projects/${segment(projectId)}/memory")
    }

    suspend fun manageProjectMemory(
        projectId: String,
        action: String,
        content: String = "",
        category: String = "fact",
    ): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            if (action != "clear") {
                put("category", category)
                put("content", content)
            }
        }
        executeJson("POST", "/api/projects/${segment(projectId)}/memory", body)
    }

    suspend fun manageConnector(
        action: String,
        id: String = "",
        name: String = "",
        enabled: Boolean = true,
    ): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            if (id.isNotBlank()) put("id", id)
            if (name.isNotBlank()) put("name", name)
            if (action == "toggle") put("enabled", enabled)
        }
        executeJson("POST", "/api/connectors", body)
    }

    suspend fun dataControls(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/data-controls")
    }

    suspend fun dataControlAction(
        action: String,
        sessionId: String = "",
        fileName: String = "",
    ): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            if (sessionId.isNotBlank()) put("target_session_id", sessionId)
            if (fileName.isNotBlank()) put("file_name", fileName)
        }
        executeJson("POST", "/api/data-controls/action", body)
    }

    suspend fun eval(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/eval")
    }

    suspend fun sandboxes(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/sandboxes")
    }

    suspend fun manageSandbox(action: String, command: String = ""): JsonObject = withContext(Dispatchers.IO) {
        val body = buildJsonObject {
            put("action", action)
            if (command.isNotBlank()) put("command", command)
        }
        executeJson("POST", "/api/sandboxes", body)
    }

    suspend fun wallet(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/wallet")
    }

    suspend fun setBudget(limitUsd: Double): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/wallet/budget",
            buildJsonObject { put("budget_limit_usd", limitUsd) },
        )
    }

    suspend fun browserCookies(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/browser/cookies")
    }

    suspend fun clearBrowserCookies(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/browser/cookies/clear", buildJsonObject { })
    }

    suspend fun clearCache(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/cache/clear", buildJsonObject { })
    }

    suspend fun stopPreview(previewId: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/previews", buildJsonObject {
            put("action", "stop")
            put("preview_id", previewId)
        })
    }

    suspend fun cron(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/cron")
    }

    suspend fun createScheduledTask(
        name: String,
        prompt: String,
        recurrence: String,
        time: String,
        weekday: Int = -1,
        timezone: String = java.util.TimeZone.getDefault().id,
        neverEnds: Boolean = true,
        skipConfirmations: Boolean = false,
        intervalMinutes: Int = 60,
        project: String = "",
        runOption: String = "same",
        agent: String = "Ethos",
        sandbox: String = "auto",
    ): JsonObject =
        withContext(Dispatchers.IO) {
            executeJson(
                "POST",
                "/api/cron",
                buildJsonObject {
                    put("name", name)
                    put("prompt", prompt)
                    put("recurrence", recurrence)
                    put("time", time)
                    put("weekday", weekday)
                    put("timezone", timezone)
                    put("never_ends", neverEnds)
                    put("skip_confirmations", skipConfirmations)
                    put("interval_minutes", intervalMinutes)
                    put("project", project)
                    put("run_option", runOption)
                    put("agent", agent)
                    put("sandbox", sandbox)
                },
            )
        }

    suspend fun updateScheduledTask(
        jobId: String,
        name: String,
        prompt: String,
        recurrence: String,
        time: String,
        weekday: Int,
        timezone: String = java.util.TimeZone.getDefault().id,
        neverEnds: Boolean = true,
        skipConfirmations: Boolean = false,
        intervalMinutes: Int = 60,
        project: String = "",
        runOption: String = "same",
        agent: String = "Ethos",
        sandbox: String = "auto",
    ): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/cron/${segment(jobId)}", buildJsonObject {
            put("name", name)
            put("prompt", prompt)
            put("recurrence", recurrence)
            put("time", time)
            put("weekday", weekday)
            put("timezone", timezone)
            put("never_ends", neverEnds)
            put("skip_confirmations", skipConfirmations)
            put("interval_minutes", intervalMinutes)
            put("project", project)
            put("run_option", runOption)
            put("agent", agent)
            put("sandbox", sandbox)
        })
    }

    suspend fun runScheduledTask(jobId: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/cron/${segment(jobId)}", buildJsonObject { put("action", "run") })
    }

    suspend fun toggleScheduledTask(jobId: String, enabled: Boolean): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/cron/${segment(jobId)}", buildJsonObject {
            put("action", "toggle")
            put("enabled", enabled)
        })
    }

    suspend fun deleteScheduledTask(jobId: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/cron/${segment(jobId)}", buildJsonObject { put("action", "delete") })
    }

    suspend fun files(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/files")
    }

    suspend fun readFile(name: String): JsonObject = withContext(Dispatchers.IO) {
        val encoded = java.net.URLEncoder.encode(name, "UTF-8")
        executeJson("GET", "/api/files/read?name=$encoded")
    }

    suspend fun writeFile(name: String, content: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/files/write",
            buildJsonObject {
                put("name", name)
                put("content", content)
            },
        )
    }

    suspend fun uploadFile(
        fileName: String,
        bytes: ByteArray,
        mimeType: String = "application/octet-stream",
    ): JsonObject = withContext(Dispatchers.IO) {
        val builder = requestBuilder("/api/files")
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("file", fileName, bytes.toRequestBody(mimeType.toMediaTypeOrNull()))
            .build()
        client.newCall(builder.post(body).build()).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw EthosApiException(errorFrom(text, response.code), response.code)
            }
            if (text.isBlank()) return@withContext buildJsonObject { }
            (parseJson(text) as? JsonObject) ?: buildJsonObject { }
        }
    }

    suspend fun apps(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/apps")
    }

    suspend fun games(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/games")
    }

    suspend fun mobileApps(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/mobile-apps")
    }

    suspend fun manageApp(kind: String, action: String, slug: String): JsonObject = withContext(Dispatchers.IO) {
        val path = when (kind) {
            "games" -> "/api/games"
            "mobile_apps" -> "/api/mobile-apps"
            else -> "/api/apps"
        }
        executeJson(
            "POST",
            path,
            buildJsonObject {
                put("action", action)
                put("slug", slug)
            },
        )
    }

    suspend fun triggerMail(subject: String, body: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/mail-ethos/trigger",
            buildJsonObject {
                put("subject", subject)
                put("body", body)
            },
        )
    }

    suspend fun sessions(query: String = ""): JsonObject = withContext(Dispatchers.IO) {
        val path = if (query.isBlank()) {
            "/api/sessions"
        } else {
            "/api/sessions?q=" + java.net.URLEncoder.encode(query.trim(), "UTF-8")
        }
        executeJson("GET", path)
    }

    suspend fun resumeState(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/sessions/resume")
    }

    suspend fun plan(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/plan")
    }

    suspend fun confirmChat(confirmationId: String, approved: Boolean): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/chat/confirm",
            buildJsonObject {
                put("confirmation_id", confirmationId)
                put("approved", approved)
            },
        )
    }

    suspend fun sessionMeta(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/session/meta")
    }

    suspend fun updateSessionMeta(patch: JsonObject): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/session/meta", patch)
    }

    suspend fun deleteCurrentSession(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/session/delete", buildJsonObject { })
    }

    suspend fun history(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/history")
    }

    suspend fun usage(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/usage")
    }

    suspend fun modelSettings(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("GET", "/api/model")
    }

    suspend fun discoverModels(provider: String, baseUrl: String, apiKey: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/models/discover",
            buildJsonObject {
                put("provider", provider)
                put("base_url", baseUrl)
                put("api_key", apiKey)
            },
        )
    }

    suspend fun updateModelSettings(
        provider: String,
        model: String,
        enableReflection: Boolean,
        enableCache: Boolean,
        baseUrl: String? = null,
        apiKey: String? = null,
        apiMode: String = "auto",
        reinitLlm: Boolean = false,
    ): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/model",
            buildJsonObject {
                put("provider", provider)
                put("model", model)
                put("enable_reflection", enableReflection)
                put("enable_cache", enableCache)
                if (baseUrl != null) put("base_url", baseUrl)
                if (apiKey != null) put("api_key", apiKey)
                put("api_mode", apiMode)
                put("reinit_llm", reinitLlm)
            },
        )
    }

    suspend fun rate(stars: Int): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/usage/rating", buildJsonObject { put("stars", stars) })
    }

    suspend fun switchSession(sessionId: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/session/switch",
            buildJsonObject { put("session_id", sessionId) },
        )
    }

    suspend fun newSession(): JsonObject = withContext(Dispatchers.IO) {
        executeJson("POST", "/api/sessions/reset", buildJsonObject { })
    }

    suspend fun cancelChat(requestId: String) = withContext(Dispatchers.IO) {
        runCatching {
            executeJson(
                "POST",
                "/api/chat/cancel",
                buildJsonObject { put("request_id", requestId) },
            )
        }
    }

    suspend fun chatOnce(message: String): JsonObject = withContext(Dispatchers.IO) {
        executeJson(
            "POST",
            "/api/chat",
            buildJsonObject { put("message", message) },
        )
    }

    /**
     * Opens POST /api/chat/stream and forwards each SSE "data: {...}" object.
     * Returns when the server sends done/error/cancelled or the stream closes.
     */
    suspend fun streamChat(
        message: String,
        requestId: String,
        resume: Boolean = false,
        resumeSessionId: String = "",
        onEvent: (JsonObject) -> Unit,
    ) = withContext(Dispatchers.IO) {
        val payload = buildJsonObject {
            put("message", message)
            put("request_id", requestId)
            put("resume", resume)
            if (resumeSessionId.isNotBlank()) put("resume_session_id", resumeSessionId)
        }
        val request = requestBuilder("/api/chat/stream")
            .header("Accept", "text/event-stream")
            .post(payload.toString().toRequestBody(jsonMedia))
            .build()

        streamClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                val text = response.body?.string().orEmpty()
                throw EthosApiException(errorFrom(text, response.code), response.code)
            }
            val source = response.body?.source()
                ?: throw EthosApiException("The server did not open a response stream.")
            val dataLines = mutableListOf<String>()
            var sawTerminalEvent = false
            var sawAnyEvent = false
            fun dispatchEvent() {
                if (dataLines.isEmpty()) return
                val raw = dataLines.joinToString("\n").trim()
                dataLines.clear()
                if (raw.isEmpty()) return
                val event = runCatching { json.parseToJsonElement(raw).jsonObject }.getOrNull() ?: return
                sawAnyEvent = true
                onEvent(event)
                if (event.bool("done") || ("error" in event) || event.bool("cancelled")) sawTerminalEvent = true
            }
            while (true) {
                val line = source.readUtf8Line() ?: break
                when {
                    line.isEmpty() -> dispatchEvent()
                    line.startsWith(":") -> Unit
                    line.startsWith("data:") -> dataLines += line.removePrefix("data:").removePrefix(" ")
                }
                if (sawTerminalEvent) break
            }
            if (!sawTerminalEvent) dispatchEvent()
            if (!sawTerminalEvent) {
                val detail = if (sawAnyEvent) "The server closed the response stream without a completion event." else "The server closed the response stream without sending any events."
                throw EthosApiException(detail)
            }
        }
    }
}
