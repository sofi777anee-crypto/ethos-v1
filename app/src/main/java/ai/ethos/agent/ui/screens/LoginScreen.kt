package ai.ethos.agent.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.components.EthosTextField
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.PillLightButton
import ai.ethos.agent.ui.components.SegTabs
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText

@Composable
fun LoginScreen(
    state: EthosUiState,
    onLogin: (String, String, Boolean) -> Unit,
    onChangeServer: () -> Unit,
) {
    val colors = LocalEthosColors.current
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var tab by remember { mutableStateOf(0) }
    val register = tab == 1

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
                .widthIn(max = 390.dp)
                .padding(24.dp)
                .clip(RoundedCornerShape(24.dp))
                .background(colors.surface)
                .padding(horizontal = 22.dp, vertical = 26.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(text = ethosUiText("Ethos"),
                color = colors.text,
                fontSize = 26.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = (-0.3).sp,
            )
            Spacer(Modifier.height(4.dp))
            Text(text = ethosUiText("Sign in to your workspace"),
                color = colors.muted,
                fontSize = 13.5.sp,
            )
            Spacer(Modifier.height(18.dp))
            SegTabs(
                options = listOf("Sign In", "Create Account"),
                selectedIndex = tab,
                onSelect = { tab = it },
            )
            Spacer(Modifier.height(12.dp))
            EthosTextField(
                value = email,
                onValueChange = { email = it },
                placeholder = "Email address",
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
            )
            Spacer(Modifier.height(10.dp))
            EthosTextField(
                value = password,
                onValueChange = { password = it },
                placeholder = "Password (min 6 chars)",
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                visualTransformation = PasswordVisualTransformation(),
            )
            if (!state.error.isNullOrBlank()) {
                Spacer(Modifier.height(10.dp))
                Text(
                    text = state.error,
                    color = colors.danger,
                    fontSize = 13.sp,
                    textAlign = TextAlign.Center,
                    lineHeight = 18.sp,
                )
            }
            Spacer(Modifier.height(14.dp))
            PillDarkButton(
                text = if (state.loading) "Please wait…" else if (register) "Create Account" else "Sign In",
                onClick = { onLogin(email, password, register) },
                enabled = !state.loading,
            )
            Spacer(Modifier.height(10.dp))
            PillLightButton(
                text = "Change Server",
                onClick = onChangeServer,
                enabled = !state.loading,
            )
            Spacer(Modifier.height(2.dp))
            Text(
                text = state.remoteUrl.ifBlank { "No server configured" },
                color = colors.muted,
                fontSize = 11.5.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.clickable(onClick = onChangeServer),
            )
        }
    }
}
