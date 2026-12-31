package ai.ethos.agent.runtime

/**
 * Validates archive entries extracted into the local runtime rootfs.
 *
 * The Ubuntu base archive is checksum-verified, but a symlink whose resolved
 * target escapes the rootfs could still be used to write outside app-private
 * storage. Absolute symlinks are allowed because PRoot resolves them inside
 * the guest rootfs.
 */
object RuntimeArchivePolicy {
    fun symlinkTargetWithinRoot(entryName: String, linkName: String): Boolean {
        if (linkName.contains('\u0000')) return false
        val cleanLink = linkName.replace('\\', '/')
        if (cleanLink.isBlank()) return false
        val entryDir = entryName.replace('\\', '/').substringBeforeLast('/', "")
        val combined = if (cleanLink.startsWith("/")) cleanLink else "$entryDir/$cleanLink"
        var depth = 0
        for (part in combined.split('/')) {
            when {
                part.isEmpty() || part == "." -> Unit
                part == ".." -> {
                    depth -= 1
                    if (depth < 0) return false
                }
                else -> depth += 1
            }
        }
        return true
    }
}
