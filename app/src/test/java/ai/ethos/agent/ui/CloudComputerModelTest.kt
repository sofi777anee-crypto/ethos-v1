package ai.ethos.agent.ui

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CloudComputerModelTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun parseReportsRuntimeAndSandboxDetails() {
        val data = json.parseToJsonElement(
            """{
                "ok": true,
                "docker_available": false,
                "e2b_configured": true,
                "preferred_provider": "e2b",
                "sandboxes": [
                    {"tenant_id": "t1", "sandbox_id": "sbx-1", "mode": "e2b", "image": "base", "status": "running", "container_name": "ethos_sbx_t1"}
                ]
            }"""
        ).jsonObject

        val state = CloudComputerModel.parse(data)

        assertTrue(state.e2bConfigured)
        assertFalse(state.dockerAvailable)
        assertTrue(state.runtimeReady)
        assertEquals("e2b", state.preferredProvider)
        assertEquals(1, state.sandboxes.size)
        val sn = state.sandboxes.first()
        assertEquals("sbx-1", sn.sandboxId)
        assertEquals("e2b", sn.mode)
        assertEquals("running", sn.status)
    }

    @Test
    fun parseWithoutRuntimeIsNotReady() {
        val data = json.parseToJsonElement(
            """{"ok": true, "docker_available": false, "e2b_configured": false, "sandboxes": []}"""
        ).jsonObject

        val state = CloudComputerModel.parse(data)

        assertFalse(state.runtimeReady)
        assertTrue(state.sandboxes.isEmpty())
    }
}
