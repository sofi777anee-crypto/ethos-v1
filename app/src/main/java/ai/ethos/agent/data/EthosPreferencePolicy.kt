package ai.ethos.agent.data

data class PreferenceResolution(
    val value: String,
    val persistLocal: Boolean,
    val syncNeeded: Boolean,
)

/**
 * Decides which preference value should drive the UI.
 *
 * A choice made on this device is authoritative until it reaches the server;
 * server changes are only adopted while the user has not made a local choice.
 * This prevents background profile refreshes from flipping the UI language or
 * appearance while navigating between screens.
 */
object EthosPreferencePolicy {
    fun resolve(
        localValue: String,
        localExplicit: Boolean,
        serverValue: String?,
    ): PreferenceResolution {
        val local = localValue.trim()
        val server = serverValue?.trim().orEmpty()
        if (localExplicit) {
            return PreferenceResolution(
                value = local,
                persistLocal = false,
                syncNeeded = serverValue != null && server != local,
            )
        }
        if (server.isNotEmpty()) {
            return PreferenceResolution(
                value = server,
                persistLocal = server != local,
                syncNeeded = false,
            )
        }
        return PreferenceResolution(value = local, persistLocal = false, syncNeeded = false)
    }
}
