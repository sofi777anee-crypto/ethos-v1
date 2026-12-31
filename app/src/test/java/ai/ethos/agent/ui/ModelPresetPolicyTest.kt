package ai.ethos.agent.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelPresetPolicyTest {
    @Test
    fun geminiPresetsUseGeminiModels() {
        val max = ModelPresetPolicy.selection("max", "gemini", "gemini-2.5-flash")
        assertEquals("gemini", max.provider)
        assertEquals("gemini-2.5-pro", max.model)
        assertEquals("Ethos Max", max.label)
        assertTrue(max.enableReflection)
        assertFalse(max.enableCache)

        val standard = ModelPresetPolicy.selection("standard", "gemini", "gemini-2.5-pro")
        assertEquals("gemini-2.5-flash", standard.model)
        assertEquals("Ethos Standard", standard.label)
        assertTrue(standard.enableReflection)

        val lite = ModelPresetPolicy.selection("lite", "gemini", "gemini-2.5-pro")
        assertEquals("gemini-2.5-flash", lite.model)
        assertEquals("Ethos Lite", lite.label)
        assertFalse(lite.enableReflection)
        assertTrue(lite.enableCache)
    }

    @Test
    fun nonGeminiPresetsPreserveConfiguredProviderAndModel() {
        val openai = ModelPresetPolicy.selection("lite", "openai", "gpt-4o")
        assertEquals("openai", openai.provider)
        assertEquals("gpt-4o", openai.model)
        assertEquals("gpt-4o", openai.label)
        assertFalse(openai.enableReflection)
        assertTrue(openai.enableCache)

        val ollama = ModelPresetPolicy.selection("max", "Ollama", "qwen2.5-coder")
        assertEquals("ollama", ollama.provider)
        assertEquals("qwen2.5-coder", ollama.model)
        assertEquals("qwen2.5-coder", ollama.label)
        assertTrue(ollama.enableReflection)
        assertFalse(ollama.enableCache)
    }

    @Test
    fun blankProviderDefaultsToGeminiAndLabelHandlesCustomModels() {
        val fallback = ModelPresetPolicy.selection("max", "", "")
        assertEquals("gemini", fallback.provider)
        assertEquals("gemini-2.5-pro", fallback.model)

        assertEquals("gpt-4o", ModelPresetPolicy.labelFor("openai", "gpt-4o", false))
        assertEquals("Ethos Standard", ModelPresetPolicy.labelFor("gemini", "gemini-2.5-flash", true))
        assertEquals("Ethos Lite", ModelPresetPolicy.labelFor("gemini", "gemini-2.5-flash", false))
        assertEquals("Ethos Max", ModelPresetPolicy.labelFor("gemini", "gemini-2.5-pro", true))
    }
}
