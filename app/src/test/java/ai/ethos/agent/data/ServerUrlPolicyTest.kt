package ai.ethos.agent.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ServerUrlPolicyTest {
    @Test
    fun normalizesHttpsAndBareHostnamesToHttps() {
        assertEquals("https://example.com", ServerUrlPolicy.normalize("https://example.com/"))
        assertEquals("https://example.com", ServerUrlPolicy.normalize("example.com"))
        assertEquals("https://example.com:8443", ServerUrlPolicy.normalize("https://example.com:8443/"))
    }

    @Test
    fun allowsCleartextOnlyForLoopbackAndEmulatorHosts() {
        assertEquals("http://127.0.0.1:18180", ServerUrlPolicy.normalize("http://127.0.0.1:18180/"))
        assertEquals("http://localhost:18180", ServerUrlPolicy.normalize("localhost:18180"))
        assertEquals("http://10.0.2.2:18180", ServerUrlPolicy.normalize("10.0.2.2:18180"))
        assertNull(ServerUrlPolicy.normalize("http://example.com"))
        assertNull(ServerUrlPolicy.normalize("http://192.168.1.10:18180"))
    }

    @Test
    fun rejectsInvalidUrlsEmbeddedCredentialsAndUnsupportedSchemes() {
        assertNull(ServerUrlPolicy.normalize(""))
        assertNull(ServerUrlPolicy.normalize("   "))
        assertNull(ServerUrlPolicy.normalize("https://user:pass@example.com"))
        assertNull(ServerUrlPolicy.normalize("ftp://example.com"))
        assertNull(ServerUrlPolicy.normalize("not a url"))
    }
}
