package ai.ethos.agent.ui

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ConnectorHubModelTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun parseConfiguredMapsHubEntriesToUiShape() {
        val data = json.parseToJsonElement(
            """{
                "ok": true,
                "configured": [
                    {
                        "connector_id": "abc123",
                        "provider": "zapier",
                        "name": "My Zap",
                        "endpoint_url": "https://hooks.example.test/hook",
                        "api_key": "secr...oken",
                        "enabled": true
                    },
                    {"connector_id": "", "provider": "github", "name": "Missing id"}
                ],
                "catalog": [{"id": "zapier", "name": "Zapier Webhooks"}]
            }"""
        ).jsonObject

        val connectors = ConnectorHubModel.parseConfigured(data)

        assertEquals(1, connectors.size)
        val first = connectors.first()
        assertEquals("abc123", (first["id"] as JsonPrimitive).contentOrNull)
        assertEquals("My Zap", (first["name"] as JsonPrimitive).contentOrNull)
        assertEquals("zapier", (first["badge"] as JsonPrimitive).contentOrNull)
        assertTrue((first["enabled"] as? JsonPrimitive)?.booleanOrNull == true)
    }

    @Test
    fun parseConfiguredReturnsEmptyListWhenMissing() {
        val data = json.parseToJsonElement("""{"ok": true}""").jsonObject
        assertTrue(ConnectorHubModel.parseConfigured(data).isEmpty())
    }
}
