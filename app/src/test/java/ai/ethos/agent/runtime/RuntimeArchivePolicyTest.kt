package ai.ethos.agent.runtime

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RuntimeArchivePolicyTest {
    @Test
    fun allowsSymlinksThatStayInsideRootfs() {
        assertTrue(RuntimeArchivePolicy.symlinkTargetWithinRoot("usr/bin/python3", "python3.12"))
        assertTrue(RuntimeArchivePolicy.symlinkTargetWithinRoot("usr/bin/python3", "../../lib/python3.12"))
        assertTrue(RuntimeArchivePolicy.symlinkTargetWithinRoot("usr/lib/x", "/usr/share/x"))
        assertTrue(RuntimeArchivePolicy.symlinkTargetWithinRoot("a/b/c", "../b/d"))
    }

    @Test
    fun rejectsSymlinksEscapingRootfs() {
        assertFalse(RuntimeArchivePolicy.symlinkTargetWithinRoot("usr/bin/x", "../../../../etc/passwd"))
        assertFalse(RuntimeArchivePolicy.symlinkTargetWithinRoot("x", "../outside"))
        assertFalse(RuntimeArchivePolicy.symlinkTargetWithinRoot("a/b", "a\u0000b"))
        assertFalse(RuntimeArchivePolicy.symlinkTargetWithinRoot("a/b", ""))
    }
}
