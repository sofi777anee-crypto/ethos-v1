package ai.ethos.agent.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EthosPreferencePolicyTest {
    @Test
    fun explicitLocalLanguageWinsAndQueuesSync() {
        val result = EthosPreferencePolicy.resolve(
            localValue = "العربية",
            localExplicit = true,
            serverValue = "English",
        )
        assertEquals("العربية", result.value)
        assertFalse(result.persistLocal)
        assertTrue(result.syncNeeded)
    }

    @Test
    fun explicitLocalPreferenceAlreadyOnServerNeedsNoSync() {
        val result = EthosPreferencePolicy.resolve(
            localValue = "العربية",
            localExplicit = true,
            serverValue = "العربية",
        )
        assertEquals("العربية", result.value)
        assertFalse(result.persistLocal)
        assertFalse(result.syncNeeded)
    }

    @Test
    fun serverPreferenceIsAdoptedOnlyWhenThereIsNoLocalChoice() {
        val result = EthosPreferencePolicy.resolve(
            localValue = "English",
            localExplicit = false,
            serverValue = "العربية",
        )
        assertEquals("العربية", result.value)
        assertTrue(result.persistLocal)
        assertFalse(result.syncNeeded)
    }

    @Test
    fun failedProfileLoadDoesNotQueueOrOverwriteLocalPreference() {
        val result = EthosPreferencePolicy.resolve(
            localValue = "dark",
            localExplicit = true,
            serverValue = null,
        )
        assertEquals("dark", result.value)
        assertFalse(result.persistLocal)
        assertFalse(result.syncNeeded)
    }

    @Test
    fun blankServerValueKeepsCurrentLocalPreference() {
        val result = EthosPreferencePolicy.resolve(
            localValue = "light",
            localExplicit = false,
            serverValue = "",
        )
        assertEquals("light", result.value)
        assertFalse(result.persistLocal)
        assertFalse(result.syncNeeded)
    }
}
