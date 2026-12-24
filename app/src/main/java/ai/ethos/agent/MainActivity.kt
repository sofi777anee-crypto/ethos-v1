package ai.ethos.agent

import android.content.res.Configuration
import android.graphics.drawable.ColorDrawable
import android.os.Bundle
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.toArgb
import androidx.core.view.WindowCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import ai.ethos.agent.data.EthosSettings
import ai.ethos.agent.ui.EthosApp
import ai.ethos.agent.ui.EthosViewModel
import ai.ethos.agent.ui.theme.EthosTheme
import ai.ethos.agent.ui.theme.resolveEthosBackground
import ai.ethos.agent.ui.theme.resolveEthosDark

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        // Resolve the saved appearance before the first frame so the window
        // background, system bars and dialog theme match the chosen mode from
        // the start instead of flashing a white platform window.
        val settings = EthosSettings(applicationContext)
        val systemDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES
        val initialDark = resolveEthosDark(settings.appearance, systemDark)
        setTheme(if (initialDark) R.style.Theme_EthosAgent_Dark else R.style.Theme_EthosAgent_Light)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = if (initialDark) {
                SystemBarStyle.dark(Color.TRANSPARENT)
            } else {
                SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
            },
            navigationBarStyle = if (initialDark) {
                SystemBarStyle.dark(Color.TRANSPARENT)
            } else {
                SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
            },
        )
        window.setBackgroundDrawable(ColorDrawable(resolveEthosBackground(settings.appearance, systemDark).toArgb()))
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !initialDark
            isAppearanceLightNavigationBars = !initialDark
        }
        var appliedDark = initialDark
        setContent {
            val viewModel: EthosViewModel = viewModel()
            val state by viewModel.uiState.collectAsStateWithLifecycle()
            val systemDarkNow = isSystemInDarkTheme()
            val dark = resolveEthosDark(state.appearance, systemDarkNow)
            SideEffect {
                val controller = WindowCompat.getInsetsController(window, window.decorView)
                controller.isAppearanceLightStatusBars = !dark
                controller.isAppearanceLightNavigationBars = !dark
                if (appliedDark != dark) {
                    appliedDark = dark
                    val background = resolveEthosBackground(state.appearance, systemDarkNow)
                    window.setBackgroundDrawable(ColorDrawable(background.toArgb()))
                }
            }
            EthosTheme(appearance = state.appearance, language = state.language) {
                EthosApp(viewModel = viewModel, state = state)
            }
        }
    }
}
