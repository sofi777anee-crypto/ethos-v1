package ai.ethos.agent.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull

data class CloudSandboxInfo(
    val tenantId: String,
    val sandboxId: String,
    val containerName: String,
    val mode: String,
    val image: String,
    val status: String,
)

data class CloudComputerState(
    val dockerAvailable: Boolean = false,
    val e2bConfigured: Boolean = false,
    val preferredProvider: String = "",
    val sandboxes: List<CloudSandboxInfo> = emptyList(),
) {
    val runtimeReady: Boolean get() = dockerAvailable || e2bConfigured
}

object CloudComputerModel {
    private fun raw(obj: JsonObject, key: String): String =
        (obj[key] as? JsonPrimitive)?.contentOrNull.orEmpty()

    fun parse(data: JsonObject): CloudComputerState {
        val sandboxes = (data["sandboxes"] as? JsonArray).orEmpty().mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            CloudSandboxInfo(
                tenantId = raw(obj, "tenant_id"),
                sandboxId = raw(obj, "sandbox_id"),
                containerName = raw(obj, "container_name"),
                mode = raw(obj, "mode"),
                image = raw(obj, "image"),
                status = raw(obj, "status"),
            )
        }
        return CloudComputerState(
            dockerAvailable = (data["docker_available"] as? JsonPrimitive)?.booleanOrNull ?: false,
            e2bConfigured = (data["e2b_configured"] as? JsonPrimitive)?.booleanOrNull ?: false,
            preferredProvider = raw(data, "preferred_provider"),
            sandboxes = sandboxes,
        )
    }
}
