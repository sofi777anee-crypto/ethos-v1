package ai.ethos.agent.runtime

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/**
 * Copies user data from the old runtime location (`rootfs/opt/ethos`) into the
 * durable data root outside the rootfs.
 *
 * The rootfs is replaced whenever the Ubuntu layout version changes, and the
 * server source directory is replaced on every server update, so user data must
 * live outside both. Existing destination files are never overwritten: the
 * durable copy is newer than any leftover copy inside the rootfs.
 */
object RuntimeDataMigration {
    val defaultEntries: List<String> = listOf(
        "profiles",
        "data",
        "workspace",
        "profile.json",
        "conversations",
        "backups",
    )

    fun migrate(
        legacyRoot: File,
        dataRoot: File,
        entries: List<String> = defaultEntries,
    ): Int {
        if (!dataRoot.exists() && !dataRoot.mkdirs() && !dataRoot.isDirectory) return 0
        if (!legacyRoot.isDirectory) return 0
        var copied = 0
        entries.forEach { name ->
            val source = File(legacyRoot, name)
            if (source.exists()) {
                copied += mergeTree(source, File(dataRoot, name))
            }
        }
        return copied
    }

    private fun mergeTree(source: File, destination: File): Int {
        if (source.isDirectory) {
            if (destination.exists() && !destination.isDirectory) return 0
            if (!destination.exists() && !destination.mkdirs() && !destination.isDirectory) return 0
            var copied = 0
            source.listFiles()?.sortedBy { it.name }?.forEach { child ->
                copied += mergeTree(child, File(destination, child.name))
            }
            return copied
        }
        if (!source.isFile || destination.exists()) return 0
        val parent = destination.parentFile
        if (parent != null && !parent.exists() && !parent.mkdirs() && !parent.isDirectory) return 0
        val temporary = File(parent, ".${destination.name}.migrating")
        return try {
            source.copyTo(temporary, overwrite = true)
            try {
                Files.move(temporary.toPath(), destination.toPath(), StandardCopyOption.ATOMIC_MOVE)
            } catch (_: Exception) {
                Files.move(temporary.toPath(), destination.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
            destination.setLastModified(source.lastModified())
            1
        } catch (_: Exception) {
            temporary.delete()
            0
        }
    }
}
