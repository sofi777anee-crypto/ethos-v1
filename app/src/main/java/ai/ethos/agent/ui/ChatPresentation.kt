package ai.ethos.agent.ui

import ai.ethos.agent.data.arr
import ai.ethos.agent.data.bool
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import java.util.UUID
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

data class ChatMessage(
    val id: String,
    val role: String,
    val content: String,
    val streaming: Boolean = false,
    val draft: String = "",
    val timeline: List<ChatTimelineEntry> = emptyList(),
    val artifacts: List<JsonObject> = emptyList(),
    val outcome: String = "completed",
    val status: String = "",
    val timestamp: String = "",
    val startedAtMs: Long = 0L,
    val finishedAtMs: Long = 0L,
    val durationMs: Long = 0L,
)

data class ChatExecutionStep(
    val callId: String,
    val tool: String,
    val label: String,
    val state: String = "running",
    val preview: String = "",
    val arguments: JsonObject = JsonObject(emptyMap()),
)

data class ChatTimelineEntry(
    val id: String,
    val type: String,
    val text: String = "",
    val step: ChatExecutionStep? = null,
    val preview: ChatLivePreview? = null,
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
    val imageDataUri: String = "",
    val screenshotUrl: String = "",
)

fun stepCategory(tool: String): String = when {
    listOf("write", "edit", "patch").any { it in tool } -> "edited"
    listOf("read", "parse", "spill").any { it in tool } -> "read"
    listOf("search", "browse", "browser", "crawl").any { it in tool } -> "web"
    else -> "ops"
}

fun friendlyStepLabel(tool: String, args: JsonObject): String {
    val labels = mapOf(
        "write_workspace_file" to "Write file", "edit_workspace_file" to "Edit file",
        "read_workspace_file" to "Read file", "run_linux_command" to "Run command",
        "run_python_code" to "Run Python", "webapp_publish" to "Publish preview",
        "webapp_verify" to "Verify site",
        "verify_work" to "Verify work", "deliver_file" to "Prepare file",
        "web_search" to "Search the web", "browse_url" to "Browse page",
        "browser_open" to "Open page",
    )
    val label = labels[tool] ?: tool.replace('_', ' ').replaceFirstChar { it.uppercase() }
    val detail = listOf("path", "url", "query").firstNotNullOfOrNull { args.str(it).takeIf(String::isNotBlank) }
    return if (detail.isNullOrBlank()) label else "$label: ${detail.take(100)}"
}

fun executionStepDescription(value: JsonObject, tool: String, args: JsonObject): String {
    val explanation = value.str("explanation").ifBlank { args.str("explanation") }.trim()
    val looksInternal = explanation.isBlank() || explanation.equals(tool, ignoreCase = true) ||
        explanation.contains("```") || explanation.contains("\n") ||
        explanation.matches(Regex("(?i)^(run|python|bash|sh|cd|npm|gradle|git)\\s+.*"))
    if (!looksInternal) return explanation.replace(Regex("\\s+"), " ").take(150)
    return friendlyStepLabel(tool, args)
}

fun executionSummary(steps: List<ChatExecutionStep>, arabic: Boolean): String {
    val counts = steps.groupingBy { stepCategory(it.tool) }.eachCount()
    val parts = if (arabic) listOfNotNull(
        counts["edited"]?.takeIf { it > 0 }?.let { "تم تعديل $it ${if (it == 1) "ملف" else "ملفات"}" },
        counts["read"]?.takeIf { it > 0 }?.let { "تمت قراءة $it ${if (it == 1) "ملف" else "ملفات"}" },
        counts["web"]?.takeIf { it > 0 }?.let { "بحث في الويب ($it)" },
        counts["ops"]?.takeIf { it > 0 }?.let { "${it} خطوات أخرى" },
    ) else listOfNotNull(
        counts["edited"]?.takeIf { it > 0 }?.let { "Edited $it ${if (it == 1) "file" else "files"}" },
        counts["read"]?.takeIf { it > 0 }?.let { "Read $it ${if (it == 1) "file" else "files"}" },
        counts["web"]?.takeIf { it > 0 }?.let { "Web search ($it)" },
        counts["ops"]?.takeIf { it > 0 }?.let { "${it} more ${if (it == 1) "step" else "steps"}" },
    )
    return parts.joinToString(" · ")
}

fun localizedStepDescription(step: ChatExecutionStep, arabic: Boolean): String {
    if (!arabic) return step.label
    val labels = mapOf(
        "write_workspace_file" to "كتابة ملف", "edit_workspace_file" to "تعديل ملف",
        "read_workspace_file" to "قراءة ملف", "run_linux_command" to "تشغيل أمر",
        "run_python_code" to "تشغيل Python", "webapp_publish" to "نشر المعاينة",
        "webapp_verify" to "فحص الموقع",
        "verify_work" to "التحقق من العمل", "deliver_file" to "تجهيز الملف",
        "web_search" to "البحث في الويب", "browse_url" to "تصفح صفحة",
        "browser_open" to "فتح صفحة",
    )
    if (step.label != friendlyStepLabel(step.tool, step.arguments)) return step.label
    val detail = listOf("path", "url", "query").firstNotNullOfOrNull { step.arguments.str(it).takeIf(String::isNotBlank) }
    val label = labels[step.tool] ?: "تنفيذ خطوة"
    return if (detail.isNullOrBlank()) label else "$label: ${detail.take(100)}"
}

fun formatExecutionDuration(elapsedMs: Long, arabic: Boolean, working: Boolean = false): String {
    val totalSeconds = (elapsedMs.coerceAtLeast(0L) / 1000L)
    val hours = totalSeconds / 3600
    val minutes = (totalSeconds % 3600) / 60
    val seconds = totalSeconds % 60
    val prefix = when {
        arabic && working -> "يعمل منذ"
        arabic -> "عمل لمدة"
        working -> "Working for"
        else -> "Worked for"
    }
    return if (arabic) {
        when {
            hours > 0 -> "$prefix $hours س و$minutes د و$seconds ث"
            minutes > 0 -> "$prefix $minutes د و$seconds ث"
            else -> "$prefix $seconds ث"
        }
    } else {
        when {
            hours > 0 -> "$prefix ${hours}h ${minutes}m ${seconds}s"
            minutes > 0 -> "$prefix ${minutes}m ${seconds}s"
            else -> "$prefix ${seconds}s"
        }
    }
}

fun stepFromJson(value: JsonObject, defaultState: String = "completed"): ChatExecutionStep {
    val tool = value.str("name").ifBlank { value.str("tool").ifBlank { "tool" } }
    val args = value.obj("arguments") ?: JsonObject(emptyMap())
    val label = executionStepDescription(value, tool, args)
    return ChatExecutionStep(value.str("call_id").ifBlank { UUID.randomUUID().toString() }, tool, label,
        value.str("state").ifBlank { defaultState }, value.str("preview"), args)
}

fun previewFromJson(value: JsonObject) = ChatLivePreview(
    tab = value.str("tab").ifBlank { "workspace" }, title = value.str("title"),
    status = value.str("status"), command = value.str("command"), path = value.str("path"),
    url = value.str("url"), text = value.str("text"), content = value.str("content"),
    output = value.str("output"), imageDataUri = value.str("image_data_uri"), screenshotUrl = value.str("screenshot_url"),
)

fun artifactKey(value: JsonObject): String = value.obj("file")?.let {
    "file:${it.str("path").ifBlank { it.str("download_url") }}"
} ?: value.obj("site")?.let {
    "site:${it.str("preview_id").ifBlank { it.str("public_url").ifBlank { it.str("entry_url") } }}"
} ?: value.toString()

fun parseChatHistory(history: JsonObject): List<ChatMessage> = history.arr("messages").orEmpty().mapIndexedNotNull { index, element ->
    val item = element as? JsonObject ?: return@mapIndexedNotNull null
    val ui = item.obj("ui")
    val events = mutableListOf<ChatTimelineEntry>()
    fun note(type: String, text: String) {
        if (text.isNotBlank()) events += ChatTimelineEntry("history-$index-${events.size}", type, text)
    }
    fun step(value: JsonObject) {
        events += ChatTimelineEntry("history-$index-${events.size}", "step", step = stepFromJson(value))
    }
    val savedSteps = ui?.arr("steps").orEmpty().mapNotNull { it as? JsonObject }
        .associateBy { it.str("call_id") }
    val timeline = ui?.arr("timeline")
    if (timeline != null) {
        timeline.forEach { entry ->
            val event = entry as? JsonObject ?: return@forEach
            when (event.str("type")) {
                "intro", "progress_note" -> note(event.str("type"), event.str("text"))
                "tool_step" -> event.obj("step")?.let { saved ->
                    val updated = savedSteps[saved.str("call_id")]?.let { state ->
                        JsonObject(saved.toMutableMap().apply {
                            put("state", state["state"] ?: JsonPrimitive("completed"))
                            if ("preview" in state) put("preview", state.getValue("preview"))
                        })
                    } ?: saved
                    step(updated)
                }
            }
        }
    } else {
        ui?.arr("intro").orEmpty().forEach { note("intro", (it as? JsonPrimitive)?.contentOrNull.orEmpty()) }
        ui?.arr("steps").orEmpty().forEach { (it as? JsonObject)?.let(::step) }
    }
    val artifacts = ui?.arr("artifacts").orEmpty().mapNotNull { it as? JsonObject }.distinctBy(::artifactKey)
    if (item.str("content").isBlank() && events.isEmpty() && artifacts.isEmpty()) return@mapIndexedNotNull null
    ChatMessage(
        id = "history-$index-${item.str("timestamp")}", role = item.str("role").ifBlank { "assistant" },
        content = item.str("content"), timeline = events, artifacts = artifacts,
        outcome = ui?.str("outcome").orEmpty().ifBlank { "completed" }, timestamp = item.str("timestamp"),
        durationMs = ui?.get("duration_ms")?.let { (it as? JsonPrimitive)?.contentOrNull?.toLongOrNull() } ?: 0L,
    )
}

fun finishChatMessage(message: ChatMessage, outcome: String, content: String): ChatMessage {
    val terminal = outcome in setOf("completed", "stopped", "failed")
    if (!terminal) return message
    val terminalSteps = message.timeline.map { entry ->
        val step = entry.step ?: return@map entry
        if (step.state in setOf("preparing", "running")) {
            entry.copy(step = step.copy(state = if (outcome == "completed") "unconfirmed" else outcome))
        } else entry
    }
    val finishedAt = message.finishedAtMs.takeIf { it > 0L } ?: System.currentTimeMillis()
    return message.copy(
        content = content,
        draft = "",
        timeline = terminalSteps,
        outcome = outcome,
        status = outcome,
        streaming = false,
        finishedAtMs = finishedAt,
        durationMs = message.durationMs.takeIf { it > 0L }
            ?: if (message.startedAtMs > 0L) (finishedAt - message.startedAtMs).coerceAtLeast(0L) else 0L,
    )
}

/** Reduces only public server events. Drafts never become a committed answer. */
fun reduceChatEvent(message: ChatMessage, event: JsonObject): ChatMessage {
    if (!message.streaming) return message
    var draft = message.draft
    var status = message.status
    var timeline = message.timeline.toMutableList()
    var artifacts = message.artifacts
    fun addNote(text: String) {
        if (text.isBlank()) return
        if (timeline.lastOrNull()?.let { it.type == "progress_note" && it.text == text } == true) return
        timeline += ChatTimelineEntry(UUID.randomUUID().toString(), "progress_note", text)
    }
    if (event.str("status").isNotEmpty() && !event.bool("heartbeat")) status = event.str("status")
    if (event.bool("draft_reset") || event.bool("stream_reset")) {
        draft = ""
        timeline.removeAll { it.step?.state == "preparing" }
    }
    // A whitespace token is significant when tokens split words or Markdown blocks.
    draft += event.str("draft_token").ifEmpty { event.str("token") }
    val introIndex = timeline.indexOfFirst { it.type == "intro" }
    if (event.bool("intro_reset") || "intro" in event || "intro_token" in event) {
        val old = if (event.bool("intro_reset")) "" else timeline.getOrNull(introIndex)?.text.orEmpty()
        val intro = if ("intro" in event) event.str("intro") else old + event.str("intro_token")
        if (introIndex >= 0) timeline[introIndex] = timeline[introIndex].copy(text = intro)
        else timeline.add(0, ChatTimelineEntry(UUID.randomUUID().toString(), "intro", intro))
    }
    if (event.str("progress_note").isNotBlank()) {
        draft = ""
        addNote(event.str("progress_note"))
    }
    for ((field, state) in listOf("tool_preparing" to "preparing", "tool_step" to "running")) {
        val value = event.obj(field) ?: continue
        val step = stepFromJson(value, state)
        val callId = value.str("call_id")
        val index = timeline.indexOfLast { entry -> entry.step?.let {
            if (callId.isNotBlank()) it.callId == callId else it.tool == step.tool && it.state == "preparing"
        } == true }
        if (index >= 0 && state == "preparing" && timeline[index].step?.state != "preparing") continue
        if (state == "running") { addNote(draft.trim()); draft = ""; status = step.label }
        if (index >= 0) timeline[index] = timeline[index].copy(step = step.copy(callId = timeline[index].step!!.callId))
        else timeline += ChatTimelineEntry(UUID.randomUUID().toString(), "step", step = step)
    }
    event.obj("tool_result")?.let { result ->
        val id = result.str("call_id")
        val index = timeline.indexOfFirst { entry -> entry.step?.let {
            if (id.isNotBlank()) it.callId == id else it.tool == result.str("name") && it.state in setOf("preparing", "running")
        } == true }
        if (index >= 0) {
            val old = timeline[index].step!!
            val updated = old.copy(state = result.str("state").ifBlank { "completed" }, preview = result.str("preview"))
            timeline[index] = timeline[index].copy(step = updated)
            status = "${updated.state}: ${updated.label}"
        }
    }
    if (event.str("tool_progress").isNotBlank()) status = event.str("tool_progress")
    event.obj("live_preview")?.let {
        timeline += ChatTimelineEntry(UUID.randomUUID().toString(), "preview", preview = previewFromJson(it))
    }
    for (type in listOf("plan", "reflection", "human_takeover")) {
        event.obj(type)?.let { payload ->
            timeline += ChatTimelineEntry(UUID.randomUUID().toString(), type, payload.toString())
        }
    }
    if (event.obj("file") != null || event.obj("site") != null) {
        artifacts = (artifacts.filterNot { artifactKey(it) == artifactKey(event) } + event)
    }
    val outcome = when {
        event.bool("cancelled") -> "stopped"
        "error" in event -> "failed"
        event.bool("done") -> "completed"
        else -> "working"
    }
    var content = message.content
    if (outcome != "working") {
        draft = ""
        timeline = timeline.map { entry ->
            val step = entry.step
            if (step != null && step.state in setOf("preparing", "running")) entry.copy(step = step.copy(
                state = if (outcome == "completed") "unconfirmed" else outcome,
            )) else entry
        }.toMutableList()
        content = when (outcome) {
            "completed" -> event.str("reply").ifBlank { event.str("text").ifBlank { event.str("content") } }
            "stopped" -> "تم إيقاف المهمة."
            else -> event.str("error").ifBlank { "Request failed" }
        }
        status = outcome
    }
    if (event.bool("done") && content.isBlank()) content = "تم إكمال المهمة."
    if (outcome != "working") return finishChatMessage(message.copy(timeline = timeline, artifacts = artifacts), outcome, content)
    return message.copy(content = content, draft = draft, timeline = timeline, artifacts = artifacts,
        outcome = outcome, streaming = outcome == "working", status = status)
}

/** Notes split consecutive groups; preview events belong in the computer, not the chat body. */
fun chatDisplayGroups(timeline: List<ChatTimelineEntry>): List<List<ChatTimelineEntry>> {
    val groups = mutableListOf<MutableList<ChatTimelineEntry>>()
    timeline.filter { it.type != "preview" }.forEach { entry ->
        if (entry.type == "step" && groups.lastOrNull()?.lastOrNull()?.type == "step") groups.last().add(entry)
        else groups.add(mutableListOf(entry))
    }
    return groups
}
