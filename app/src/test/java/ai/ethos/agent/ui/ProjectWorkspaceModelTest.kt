package ai.ethos.agent.ui

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ProjectWorkspaceModelTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun parseProjectsReadsProjectsAssignmentsAndActiveId() {
        val data = json.parseToJsonElement(
            """{
                "ok": true,
                "projects": [
                    {"id": "proj_1", "name": "Alpha", "instructions": "Use tests"},
                    {"id": "proj_2", "name": "Beta"}
                ],
                "session_projects": {"sess-1": "proj_1"},
                "active_project_id": "proj_1"
            }"""
        ).jsonObject

        val workspace = ProjectWorkspaceModel.parseProjects(data)

        assertEquals(listOf("proj_1", "proj_2"), workspace.projects.map { it.id })
        assertEquals("Use tests", workspace.projects.first().instructions)
        assertEquals("proj_1", workspace.sessionProjects["sess-1"])
        assertEquals("proj_1", workspace.activeProjectId)
    }

    @Test
    fun parseSessionsExtractsTaskMetadata() {
        val data = json.parseToJsonElement(
            """{"sessions": [
                {"session_id": "s1", "title": "Fix build", "project_name": "Alpha"},
                {"session_id": "s2", "title": "", "project_name": ""},
                {"title": "missing id"}
            ]}"""
        ).jsonObject

        val tasks = ProjectWorkspaceModel.parseSessions(data)

        assertEquals(2, tasks.size)
        assertEquals("s1", tasks.first().sessionId)
        assertEquals("Fix build", tasks.first().title)
        assertEquals("Alpha", tasks.first().projectName)
        assertEquals("Task s2", tasks[1].title)
    }

    @Test
    fun tasksForProjectPrefersIdMappingAndFallsBackToLegacyName() {
        val sessions = listOf(
            ProjectTask("s1", "Mapped elsewhere", "Alpha"),
            ProjectTask("s2", "Legacy alpha", "Alpha"),
            ProjectTask("s3", "Mapped here", "Beta"),
            ProjectTask("s4", "Other", "Gamma"),
        )
        val mappings = mapOf("s1" to "proj_2", "s3" to "proj_1")

        val tasks = ProjectWorkspaceModel.tasksForProject("proj_1", "Alpha", sessions, mappings)

        assertEquals(listOf("s2", "s3"), tasks.map { it.sessionId })
    }

    @Test
    fun parseMemoryReadsItemContentAndSkipsInvalidRows() {
        val data = json.parseToJsonElement(
            """{"ok": true, "items": [
                {"content": "Alpha uses PostgreSQL"},
                {"content": ""},
                "not-an-object"
            ]}"""
        ).jsonObject

        val memory = ProjectWorkspaceModel.parseMemory(data)

        assertEquals(listOf("Alpha uses PostgreSQL"), memory)
    }

    @Test
    fun activeProjectIdUsesCurrentSessionMappingThenNameFallback() {
        val projects = listOf(
            ProjectInfo("proj_1", "Alpha"),
            ProjectInfo("proj_2", "Beta"),
        )
        assertEquals(
            "proj_2",
            ProjectWorkspaceModel.activeProjectId("s1", mapOf("s1" to "proj_2"), projects, "Alpha", "proj_1"),
        )
        assertEquals(
            "proj_1",
            ProjectWorkspaceModel.activeProjectId("s2", emptyMap(), projects, "Alpha", "proj_2"),
        )
        assertEquals(
            "proj_2",
            ProjectWorkspaceModel.activeProjectId("s3", emptyMap(), projects, "", "proj_2"),
        )
        assertTrue(ProjectWorkspaceModel.activeProjectId("s4", emptyMap(), projects, "Unknown", "").isEmpty())
    }
}
