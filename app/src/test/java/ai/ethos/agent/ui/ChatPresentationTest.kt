package ai.ethos.agent.ui

import ai.ethos.agent.ui.screens.formatArtifactSize
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ChatPresentationTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun draftTokensStaySeparateAndToolEventsKeepOrderAndResult() {
        var message = ChatMessage("assistant-1", "assistant", "", streaming = true)
        message = reduceChatEvent(message, json.parseToJsonElement("""{"draft_token":"Looking into it"}""").jsonObject)
        assertEquals("", message.content)
        assertEquals("Looking into it", message.draft)

        message = reduceChatEvent(message, json.parseToJsonElement("""{"progress_note":"I found the relevant files."}""").jsonObject)
        message = reduceChatEvent(message, json.parseToJsonElement("""{"tool_preparing":{"name":"read_workspace_file","call_id":"call-1"}}""").jsonObject)
        message = reduceChatEvent(message, json.parseToJsonElement("""{"tool_step":{"name":"read_workspace_file","call_id":"call-1","arguments":{"path":"README.md"}}}""").jsonObject)
        message = reduceChatEvent(message, json.parseToJsonElement("""{"tool_result":{"name":"read_workspace_file","call_id":"call-1","state":"completed","preview":"Read 12 lines"}}""").jsonObject)

        assertEquals(listOf("progress_note", "step"), message.timeline.map { it.type })
        assertEquals("completed", message.timeline.last().step?.state)
        assertEquals("Read 12 lines", message.timeline.last().step?.preview)

        message = reduceChatEvent(message, json.parseToJsonElement("""{"done":true,"reply":"Here is the answer."}""").jsonObject)
        assertFalse(message.streaming)
        assertEquals("Here is the answer.", message.content)
        assertTrue(message.draft.isEmpty())
    }

    @Test
    fun historyRestoresTimelineAndArtifactsForTheirAssistantMessage() {
        val history = json.parseToJsonElement("""{
            "messages":[
              {"role":"user","content":"Build it"},
              {"role":"assistant","content":"Done","timestamp":"t1","ui":{"duration_ms":784000,
                "timeline":[{"type":"intro","text":"I will create the page."},{"type":"tool_step","step":{"name":"write_workspace_file","call_id":"w1","arguments":{"path":"index.html"},"state":"running"}}],
                "steps":[{"name":"write_workspace_file","call_id":"w1","arguments":{"path":"index.html"},"state":"completed"}],
                "artifacts":[{"file":{"path":"index.html","file_name":"index.html"}}]
              }}
            ]
        }""").jsonObject

        val restored = parseChatHistory(history)
        assertEquals(2, restored.size)
        val assistant = restored.last()
        assertEquals(listOf("intro", "step"), assistant.timeline.map { it.type })
        assertEquals("completed", assistant.timeline.last().step?.state)
        assertEquals(1, assistant.artifacts.size)
        assertEquals(784_000L, assistant.durationMs)
    }

    @Test
    fun stoppingTurnMarksOpenStepsStoppedAndClearsDraft() {
        val running = ChatMessage(
            id = "assistant-1",
            role = "assistant",
            content = "",
            streaming = true,
            draft = "Partial private response",
            timeline = listOf(
                ChatTimelineEntry("step-1", "step", step = ChatExecutionStep("call-1", "write_workspace_file", "Write file", "running")),
            ),
        )

        val stopped = finishChatMessage(running, "stopped", "تم إيقاف المهمة.")

        assertFalse(stopped.streaming)
        assertEquals("stopped", stopped.outcome)
        assertEquals("stopped", stopped.timeline.single().step?.state)
        assertEquals("تم إيقاف المهمة.", stopped.content)
        assertTrue(stopped.draft.isEmpty())
    }

    @Test
    fun cancellationDoesNotRenderAsSuccessfulCompletion() {
        val running = ChatMessage(
            id = "assistant-1", role = "assistant", content = "", streaming = true,
            timeline = listOf(ChatTimelineEntry("step-1", "step", step = ChatExecutionStep("call-1", "tool", "Tool", "preparing"))),
        )

        val stopped = reduceChatEvent(running, json.parseToJsonElement("""{"cancelled":true}""").jsonObject)

        assertEquals("stopped", stopped.outcome)
        assertEquals("stopped", stopped.timeline.single().step?.state)
    }

    @Test
    fun executionLabelsAvoidRawToolNamesAndShellCommandDetails() {
        val fileStep = stepFromJson(json.parseToJsonElement(
            """{"name":"write_workspace_file","arguments":{"path":"workspace/index.html","command":"python secret.py"},"explanation":"write_workspace_file"}""",
        ).jsonObject)
        val commandStep = stepFromJson(json.parseToJsonElement(
            """{"name":"run_linux_command","arguments":{"command":"python secret.py"}}""",
        ).jsonObject)

        assertEquals("Write file: workspace/index.html", fileStep.label)
        assertEquals("Run command", commandStep.label)
    }

    @Test
    fun artifactSizesUseTheSameReadableUnitsAsTheWebsite() {
        assertEquals("512 B", formatArtifactSize(512))
        assertEquals("1.00 KB", formatArtifactSize(1024))
        assertEquals("1.00 MB", formatArtifactSize(1024L * 1024))
        assertEquals("1.00 GB", formatArtifactSize(1024L * 1024 * 1024))
    }

    @Test
    fun executionSummaryAndStepDescriptionsMatchTheCompactActivityStyle() {
        val steps = listOf(
            ChatExecutionStep("1", "write_workspace_file", "", arguments = json.parseToJsonElement("""{"path":"index.html"}""").jsonObject),
            ChatExecutionStep("2", "read_workspace_file", "", arguments = json.parseToJsonElement("""{"path":"README.md"}""").jsonObject),
            ChatExecutionStep("3", "web_search", "", arguments = JsonObject(emptyMap())),
        )
        val natural = stepFromJson(json.parseToJsonElement("""{"name":"write_workspace_file","explanation":"تسجيل متطلب أولوية مزود الردود الخارجي قبل مراجعة مسار التنفيذ"}""").jsonObject)
        val raw = stepFromJson(json.parseToJsonElement("""{"name":"run_linux_command","explanation":"python -m unittest tests.test_server"}""").jsonObject)

        assertEquals("Edited 1 file · Read 1 file · Web search (1)", executionSummary(steps, arabic = false))
        assertEquals("تم تعديل 1 ملف · تمت قراءة 1 ملف · بحث في الويب (1)", executionSummary(steps, arabic = true))
        assertEquals("تسجيل متطلب أولوية مزود الردود الخارجي قبل مراجعة مسار التنفيذ", natural.label)
        assertEquals("تشغيل أمر", localizedStepDescription(raw, arabic = true))
        assertEquals("Run command", raw.label)
        assertEquals("Worked for 13m 4s", formatExecutionDuration(784_000, arabic = false))
        assertEquals("عمل لمدة 13 د و4 ث", formatExecutionDuration(784_000, arabic = true))
        assertEquals("Working for 4s", formatExecutionDuration(4_000, arabic = false, working = true))
        assertEquals("يعمل منذ 4 ث", formatExecutionDuration(4_000, arabic = true, working = true))
    }

    @Test
    fun failedAndCompletedTurnsCloseAnyStepStillMarkedRunning() {
        val running = ChatMessage(
            id = "assistant-1", role = "assistant", content = "", streaming = true,
            timeline = listOf(ChatTimelineEntry("step-1", "step", step = ChatExecutionStep("call-1", "run_linux_command", "Run command", "running"))),
        )
        val failed = reduceChatEvent(running, json.parseToJsonElement("""{"error":"provider unavailable"}""").jsonObject)
        val completed = reduceChatEvent(running, json.parseToJsonElement("""{"done":true,"reply":"Finished"}""").jsonObject)

        assertEquals("failed", failed.outcome)
        assertEquals("failed", failed.timeline.single().step?.state)
        assertEquals("completed", completed.outcome)
        assertEquals("unconfirmed", completed.timeline.single().step?.state)
    }
}
