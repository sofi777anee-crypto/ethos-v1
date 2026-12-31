package ai.ethos.agent.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put

object ConnectorHubModel {
    private fun raw(obj: JsonObject, key: String): String =
        (obj[key] as? JsonPrimitive)?.contentOrNull.orEmpty()

    fun parseConfigured(data: JsonObject): List<JsonObject> =
        (data["configured"] as? JsonArray).orEmpty().mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val id = raw(obj, "connector_id")
            val name = raw(obj, "name").ifBlank { raw(obj, "provider") }
            if (id.isBlank() || name.isBlank()) return@mapNotNull null
            buildJsonObject {
                put("id", id)
                put("name", name)
                put("badge", raw(obj, "provider").ifBlank { "connector" })
                put("enabled", (obj["enabled"] as? JsonPrimitive)?.booleanOrNull ?: true)
            }
        }
}
