package ai.ethos.agent.ui.screens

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
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.components.CardGroup
import ai.ethos.agent.ui.components.EthosTextField
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.theme.LocalEthosColors

@Composable
fun SetupScreen(
    state: EthosUiState,
    onConnect: (String) -> Unit,
    onLocalNotReady: () -> Unit,
) {
    val colors = LocalEthosColors.current
    var url by remember { mutableStateOf(state.remoteUrl) }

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
            Text(
                text = "Ethos",
                color = colors.text,
                fontSize = 30.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = (-0.4).sp,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Ethos Agent · Android",
                color = colors.muted,
                fontSize = 13.5.sp,
            )
            Spacer(Modifier.height(22.dp))

            CardGroup(
                contentPadding = androidx.compose.foundation.layout.PaddingValues(20.dp),
            ) {
                Text(
                    text = "Connect to your workspace",
                    color = colors.text,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(4.dp))
                Text(
                    text = "Choose how Ethos Agent reaches the agent server.",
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
                            Text("Remote server", color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Text("Connect to a running Ethos server via HTTPS", color = colors.muted, fontSize = 12.5.sp)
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

                // Local runtime option
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(colors.bg)
                        .border(1.dp, colors.border, RoundedCornerShape(16.dp))
                        .clickable(onClick = onLocalNotReady)
                        .padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Default.Home,
                        contentDescription = null,
                        tint = colors.muted,
                        modifier = Modifier.size(22.dp),
                    )
                    Spacer(Modifier.width(10.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Local on this device", color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.width(8.dp))
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .background(colors.chipBg)
                                    .padding(horizontal = 6.dp, vertical = 2.dp),
                            ) {
                                Text("NEXT", color = colors.muted, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                        Spacer(Modifier.height(2.dp))
                        Text(
                            "Embedded Python + PRoot Ubuntu runtime will be added in the next milestone.",
                            color = colors.muted,
                            fontSize = 12.5.sp,
                            lineHeight = 17.sp,
                        )
                    }
                    if (state.loading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            strokeWidth = 2.dp,
                            color = colors.blue,
                        )
                    }
                }
            }

            Spacer(Modifier.height(18.dp))
            Text(
                text = "v0.1.0 · Native Jetpack Compose client",
                color = colors.muted,
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
            )
        }
    }
}
