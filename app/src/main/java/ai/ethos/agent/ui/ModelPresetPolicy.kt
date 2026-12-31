package ai.ethos.agent.ui

data class ModelPresetSelection(
    val provider: String,
    val model: String,
    val label: String,
    val enableReflection: Boolean,
    val enableCache: Boolean,
)

object ModelPresetPolicy {
    fun labelFor(provider: String, model: String, enableReflection: Boolean): String {
        val cleanProvider = provider.trim().lowercase()
        val cleanModel = model.trim()
        return when {
            cleanProvider == "gemini" && cleanModel == "gemini-2.5-pro" -> "Ethos Max"
            cleanProvider == "gemini" && cleanModel == "gemini-2.5-flash" ->
                if (enableReflection) "Ethos Standard" else "Ethos Lite"
            cleanModel.isNotBlank() -> cleanModel
            cleanProvider.isNotBlank() -> cleanProvider
            else -> "Ethos Lite"
        }
    }

    fun selection(mode: String, currentProvider: String, currentModel: String): ModelPresetSelection {
        val provider = currentProvider.trim().lowercase().ifBlank { "gemini" }
        val model = currentModel.trim()
        val reflection = mode == "max" || mode == "standard"
        val cache = mode != "max" && mode != "standard"
        if (provider == "gemini") {
            return when (mode) {
                "max" -> ModelPresetSelection("gemini", "gemini-2.5-pro", "Ethos Max", true, false)
                "standard" -> ModelPresetSelection("gemini", "gemini-2.5-flash", "Ethos Standard", true, false)
                else -> ModelPresetSelection("gemini", "gemini-2.5-flash", "Ethos Lite", false, true)
            }
        }
        return ModelPresetSelection(
            provider = provider,
            model = model,
            label = model.ifBlank { provider },
            enableReflection = reflection,
            enableCache = cache,
        )
    }
}
