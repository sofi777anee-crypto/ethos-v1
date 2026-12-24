package ai.ethos.agent.runtime

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RuntimeDataMigrationTest {
    @Test
    fun migratesLegacyProfileDataWithoutOverwritingDurableFiles() {
        val root = Files.createTempDirectory("ethos-migration").toFile()
        try {
            val legacy = File(root, "rootfs/opt/ethos")
            val durable = File(root, "local-runtime/ethos-data")

            File(legacy, "profiles/mobile/data/profile_state.json").apply {
                parentFile?.mkdirs()
                writeText("legacy-state")
            }
            File(legacy, "profiles/mobile/data/jobs.json").apply {
                parentFile?.mkdirs()
                writeText("[{\"job_id\":\"nightly\"}]")
            }
            File(legacy, "profiles/mobile/workspace/notes.md").apply {
                parentFile?.mkdirs()
                writeText("legacy-notes")
            }
            File(legacy, "profile.json").writeText("legacy-profile")

            // The durable copy is newer and must win over leftovers inside rootfs.
            File(durable, "profiles/mobile/data/profile_state.json").apply {
                parentFile?.mkdirs()
                writeText("durable-state")
            }
            File(durable, "profiles/mobile/data").mkdirs()

            val copied = RuntimeDataMigration.migrate(legacy, durable)

            assertEquals(3, copied)
            assertEquals(
                "durable-state",
                File(durable, "profiles/mobile/data/profile_state.json").readText(),
            )
            assertEquals(
                "[{\"job_id\":\"nightly\"}]",
                File(durable, "profiles/mobile/data/jobs.json").readText(),
            )
            assertEquals(
                "legacy-notes",
                File(durable, "profiles/mobile/workspace/notes.md").readText(),
            )
            assertEquals("legacy-profile", File(durable, "profile.json").readText())

            // No temporary migration files remain behind.
            val leftovers = durable.walkTopDown().filter { it.name.endsWith(".migrating") }.toList()
            assertTrue(leftovers.isEmpty())

            // A second migration is a no-op and never fails on existing files.
            assertEquals(0, RuntimeDataMigration.migrate(legacy, durable))
            assertEquals(
                "durable-state",
                File(durable, "profiles/mobile/data/profile_state.json").readText(),
            )
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun missingLegacyRootIsSafeAndEmptyDestinationIsCreated() {
        val root = Files.createTempDirectory("ethos-migration-empty").toFile()
        try {
            val legacy = File(root, "missing")
            val durable = File(root, "data")
            assertEquals(0, RuntimeDataMigration.migrate(legacy, durable))
            assertTrue(durable.isDirectory)
            assertFalse(legacy.exists())
        } finally {
            root.deleteRecursively()
        }
    }
}
