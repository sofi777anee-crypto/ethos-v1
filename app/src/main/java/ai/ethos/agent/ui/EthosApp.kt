package ai.ethos.agent.ui

import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.screens.ChatScreen
import ai.ethos.agent.ui.screens.HomeScreen
import ai.ethos.agent.ui.screens.LoginScreen
import ai.ethos.agent.ui.screens.ProfileScreen
import ai.ethos.agent.ui.screens.SetupScreen
import ai.ethos.agent.ui.screens.UsageDialog
import ai.ethos.agent.ui.theme.LocalEthosColors

@Composable
fun EthosApp(
    viewModel: EthosViewModel,
    state: EthosUiState,
) {
    val colors = LocalEthosColors.current
    val context = LocalContext.current

    LaunchedEffect(state.toast) {
        val message = state.toast
        if (!message.isNullOrBlank()) {
            Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
            viewModel.consumeToast()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.bg)
            .windowInsetsPadding(WindowInsets.systemBars),
    ) {
        when (state.screen) {
            AppScreen.LOADING -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .background(colors.authBg),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            text = "Ethos",
                            color = colors.text,
                            fontSize = 30.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Spacer(Modifier.height(18.dp))
                        CircularProgressIndicator(color = colors.blue, strokeWidth = 3.dp)
                    }
                }
            }

            AppScreen.SETUP -> SetupScreen(
                state = state,
                onConnect = viewModel::configureRemote,
                onLocalNotReady = viewModel::showLocalNotReady,
            )

            AppScreen.LOGIN -> LoginScreen(
                state = state,
                onLogin = viewModel::login,
                onChangeServer = viewModel::showSetup,
            )

            AppScreen.HOME -> HomeScreen(
                state = state,
                onOpenProfile = viewModel::openProfile,
                onOpenTask = viewModel::openTask,
                onCreateTask = viewModel::createNewTask,
                onComingSoon = viewModel::showToast,
            )

            AppScreen.CHAT -> ChatScreen(
                state = state,
                onBack = viewModel::goHomeFromChat,
                onSend = viewModel::sendMessage,
                onStop = viewModel::stopStreaming,
                onOpenUsage = viewModel::openUsage,
                onComingSoon = viewModel::showToast,
            )

            AppScreen.PROFILE -> ProfileScreen(
                state = state,
                onBack = viewModel::closeProfile,
                onLogout = viewModel::logout,
                onOpenUsage = viewModel::openUsage,
                onToggleLanguage = viewModel::cycleLanguage,
                onCycleAppearance = viewModel::cycleAppearance,
                onComingSoon = viewModel::showToast,
            )
        }

        if (state.loading && state.screen != AppScreen.LOADING && state.screen != AppScreen.SETUP && state.screen != AppScreen.LOGIN) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(colors.text.copy(alpha = 0.12f)),
                contentAlignment = Alignment.Center,
            ) {
                CircularProgressIndicator(color = colors.blue, strokeWidth = 3.dp)
            }
        }
    }

    if (state.usageOpen) {
        UsageDialog(
            state = state,
            onClose = viewModel::closeUsage,
            onRate = viewModel::rateTask,
        )
    }
}
