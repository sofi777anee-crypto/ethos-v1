package ai.ethos.agent.ui.screens

import ai.ethos.agent.BuildConfig
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.runtime.LocalRuntimePhase
import ai.ethos.agent.ui.components.CardGroup
import ai.ethos.agent.ui.components.EthosTextField
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText

@Composable
fun SetupScreen(
    state: EthosUiState,
    onConnect: (String) -> Unit,
    onStartLocal: (String, String, String) -> Unit,
    onStopLocal: () -> Unit,
) {
    val colors = LocalEthosColors.current
    var url by remember { mutableStateOf(state.remoteUrl) }
    var provider by remember(state.localProvider) { mutableStateOf(state.localProvider) }
    var model by remember(state.localModel) { mutableStateOf(state.localModel) }
    var apiKey by remember { mutableStateOf("") }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.authBg)
            .verticalScroll(rememberScrollState()),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .widthIn(max = 420.dp)
                .padding(horizontal = 22.dp, vertical = 28.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(text = ethosUiText("Ethos"),
                color = colors.text,
                fontSize = 30.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = (-0.4).sp,
            )
            Spacer(Modifier.height(4.dp))
            Text(text = ethosUiText("Ethos Agent · Android"),
                color = colors.muted,
                fontSize = 13.5.sp,
            )
            Spacer(Modifier.height(22.dp))

            CardGroup(
                contentPadding = androidx.compose.foundation.layout.PaddingValues(20.dp),
            ) {
                Text(text = ethosUiText("Connect to your workspace"),
                    color = colors.text,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(4.dp))
                Text(text = ethosUiText("Choose how Ethos Agent reaches the agent server."),
                    color = colors.muted,
                    fontSize = 13.5.sp,
                    lineHeight = 19.sp,
                )
                Spacer(Modifier.height(16.dp))

                // Remote server option
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(colors.bg)
                        .border(1.dp, colors.border, RoundedCornerShape(16.dp))
                        .padding(14.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Default.Share,
                            contentDescription = null,
                            tint = colors.blue,
                            modifier = Modifier.size(22.dp),
                        )
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text(ethosUiText("Remote server"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Text(ethosUiText("Connect to a running Ethos server via HTTPS"), color = colors.muted, fontSize = 12.5.sp)
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    EthosTextField(
                        value = url,
                        onValueChange = { url = it },
                        placeholder = "https://your-server.example.com",
                    )
                    if (!state.error.isNullOrBlank()) {
                        Spacer(Modifier.height(8.dp))
                        Text(
                            text = state.error,
                            color = colors.danger,
                            fontSize = 13.sp,
                            lineHeight = 18.sp,
                        )
                    }
                    Spacer(Modifier.height(12.dp))
                    PillDarkButton(
                        text = if (state.loading) "Connecting…" else "Connect to server",
                        onClick = { onConnect(url) },
                        enabled = !state.loading && url.isNotBlank(),
                    )
                }

                Spacer(Modifier.height(12.dp))

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(colors.bg)
                        .border(1.dp, colors.border, RoundedCornerShape(16.dp))
                        .padding(14.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Home, contentDescription = null, tint = colors.blue, modifier = Modifier.size(22.dp))
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text(ethosUiText("Local on this device"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Text(ethosUiText("Ubuntu + PRoot · ARM64"), color = colors.muted, fontSize = 12.5.sp)
                        }
                    }
                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf("gemini" to "Gemini", "openai" to "OpenAI").forEach { (id, label) ->
                            val selected = provider == id
                            Box(
                                modifier = Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                                    .background(if (selected) colors.darkButton else colors.inputBg)
                                    .clickable {
                                        provider = id
                                        if (model == "gemini-2.5-flash" || model == "gpt-4.1-mini") {
                                            model = if (id == "openai") "gpt-4.1-mini" else "gemini-2.5-flash"
                                        }
                                    }.padding(vertical = 10.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(label, color = if (selected) colors.darkButtonText else colors.text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                    Spacer(Modifier.height(9.dp))
                    EthosTextField(model, { model = it }, "Model name")
                    Spacer(Modifier.height(9.dp))
                    EthosTextField(
                        apiKey,
                        { apiKey = it },
                        "${if (provider == "openai") "OpenAI" else "Gemini"} API key",
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                        visualTransformation = PasswordVisualTransformation(),
                    )
                    Spacer(Modifier.height(5.dp))
                    Text(ethosUiText("First setup downloads Ubuntu and Python, then uses about 160 MB of storage. Internet is needed."),
                        color = colors.muted,
                        fontSize = 11.5.sp,
                        lineHeight = 16.sp,
                    )
                    if (state.localRuntimePhase == LocalRuntimePhase.PREPARING || state.localRuntimePhase == LocalRuntimePhase.INSTALLING) {
                        Spacer(Modifier.height(10.dp))
                        Text(state.localRuntimeMessage, color = colors.muted, fontSize = 12.5.sp, maxLines = 2)
                        Spacer(Modifier.height(6.dp))
                        if (state.localRuntimeProgress > 0) {
                            LinearProgressIndicator(progress = { state.localRuntimeProgress / 100f }, modifier = Modifier.fillMaxWidth())
                        } else {
                            LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                        }
                    }
                    val localFailure = state.localError
                        ?: if (state.localRuntimePhase == LocalRuntimePhase.FAILED) state.localRuntimeMessage else null
                    if (!localFailure.isNullOrBlank()) {
                        Spacer(Modifier.height(8.dp))
                        Text(localFailure, color = colors.danger, fontSize = 12.5.sp, lineHeight = 18.sp)
                    }
                    if (state.localRuntimePhase == LocalRuntimePhase.RUNNING) {
                        Spacer(Modifier.height(8.dp))
                        Text(ethosUiText("Local server is running. Connecting to it…"), color = colors.blue, fontSize = 12.5.sp)
                    }
                    Spacer(Modifier.height(10.dp))
                    if (state.localRuntimePhase == LocalRuntimePhase.PREPARING || state.localRuntimePhase == LocalRuntimePhase.INSTALLING) {
                        PillDarkButton("Stop setup", onClick = onStopLocal)
                    } else {
                        PillDarkButton(
                            text = if (state.localRuntimePhase == LocalRuntimePhase.RUNNING) "Connect locally" else "Start local server",
                            onClick = { onStartLocal(provider, model, apiKey) },
                            enabled = !state.loading,
                        )
                    }
                }
            }

            Spacer(Modifier.height(18.dp))
            Text(text = ethosUiText("v${BuildConfig.VERSION_NAME} · Native Jetpack Compose client"),
                color = colors.muted,
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
            )
        }
    }
}
