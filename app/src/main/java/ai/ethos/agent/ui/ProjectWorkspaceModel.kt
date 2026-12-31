package ai.ethos.agent.ui

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

data class ProjectInfo(
    val id: String,
    val name: String,
    val instructions: String = "",
)

data class ProjectTask(
    val sessionId: String,
    val title: String,
    val projectName: String = "",
)

data class ProjectWorkspace(
    val projects: List<ProjectInfo> = emptyList(),
    val sessionProjects: Map<String, String> = emptyMap(),
    val activeProjectId: String = "",
)

object ProjectWorkspaceModel {
    private fun raw(obj: JsonObject, key: String): String =
        (obj[key] as? JsonPrimitive)?.contentOrNull.orEmpty()

    fun parseProjects(data: JsonObject): ProjectWorkspace {
        val projects = (data["projects"] as? JsonArray).orEmpty().mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val id = raw(obj, "id")
            val name = raw(obj, "name")
            if (id.isBlank() || name.isBlank()) null else ProjectInfo(
                id = id,
                name = name,
                instructions = raw(obj, "instructions"),
            )
        }
        val mappings = mutableMapOf<String, String>()
        (data["session_projects"] as? JsonObject)?.forEach { (sessionId, value) ->
            val projectId = (value as? JsonPrimitive)?.contentOrNull.orEmpty()
            if (sessionId.isNotBlank() && projectId.isNotBlank()) mappings[sessionId] = projectId
        }
        return ProjectWorkspace(
            projects = projects,
            sessionProjects = mappings,
            activeProjectId = raw(data, "active_project_id"),
        )
    }

    fun parseSessions(data: JsonObject): List<ProjectTask> =
        (data["sessions"] as? JsonArray).orEmpty().mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val sessionId = raw(obj, "session_id")
            if (sessionId.isBlank()) return@mapNotNull null
            ProjectTask(
                sessionId = sessionId,
                title = raw(obj, "title").ifBlank { "Task $sessionId" },
                projectName = raw(obj, "project_name"),
            )
        }

    fun parseMemory(data: JsonObject): List<String> =
        (data["items"] as? JsonArray).orEmpty().mapNotNull { element ->
            val content = (element as? JsonObject)?.let { raw(it, "content").trim() }.orEmpty()
            content.ifBlank { null }
        }

    fun tasksForProject(
        projectId: String,
        projectName: String,
        sessions: List<ProjectTask>,
        sessionProjects: Map<String, String>,
    ): List<ProjectTask> = sessions.filter { task ->
        val mapped = sessionProjects[task.sessionId]
        if (!mapped.isNullOrBlank()) {
            mapped == projectId
        } else {
            projectId.isNotBlank() && projectName.isNotBlank() && task.projectName == projectName
        }
    }

    fun activeProjectId(
        currentSessionId: String,
        sessionProjects: Map<String, String>,
        projects: List<ProjectInfo>,
        currentProjectName: String,
        fallbackActiveId: String,
    ): String {
        sessionProjects[currentSessionId]?.takeIf { it.isNotBlank() }?.let { return it }
        if (currentProjectName.isNotBlank()) {
            projects.firstOrNull { it.name == currentProjectName }?.let { return it.id }
        }
        return fallbackActiveId
    }
}
