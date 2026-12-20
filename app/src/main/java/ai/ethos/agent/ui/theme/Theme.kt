package ai.ethos.agent.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.sp

data class EthosColors(
    val bg: Color,
    val surface: Color,
    val border: Color,
    val text: Color,
    val muted: Color,
    val green: Color,
    val blue: Color,
    val danger: Color,
    val darkButton: Color,
    val darkButtonText: Color,
    val inputBg: Color,
    val authBg: Color,
    val softBorder: Color,
    val chipBg: Color,
    val avatar: Color,
)

val EthosLightColors = EthosColors(
    bg = Color(0xFFF5F5F5),
    surface = Color(0xFFFFFFFF),
    border = Color(0xFFE5E7EB),
    text = Color(0xFF18181B),
    muted = Color(0xFF71717A),
    green = Color(0xFF16A34A),
    blue = Color(0xFF2563EB),
    danger = Color(0xFFDC2626),
    darkButton = Color(0xFF18181B),
    darkButtonText = Color(0xFFFFFFFF),
    inputBg = Color(0xFFF4F4F5),
    authBg = Color(0xFFF6F6F7),
    softBorder = Color(0xFFECECEE),
    chipBg = Color(0xFFE9E9EC),
    avatar = Color(0xFF0D7C66),
)

val EthosDarkColors = EthosColors(
    bg = Color(0xFF111113),
    surface = Color(0xFF1C1C1F),
    border = Color(0xFF2C2C30),
    text = Color(0xFFF4F4F5),
    muted = Color(0xFFA1A1AA),
    green = Color(0xFF22C55E),
    blue = Color(0xFF3B82F6),
    danger = Color(0xFFEF4444),
    darkButton = Color(0xFFF4F4F5),
    darkButtonText = Color(0xFF18181B),
    inputBg = Color(0xFF23262F),
    authBg = Color(0xFF0F1115),
    softBorder = Color(0xFF2B2F3A),
    chipBg = Color(0xFF23262F),
    avatar = Color(0xFF0D7C66),
)

val LocalEthosColors = staticCompositionLocalOf { EthosLightColors }

@Composable
fun EthosTheme(
    appearance: String,
    language: String,
    content: @Composable () -> Unit,
) {
    val systemDark = isSystemInDarkTheme()
    val dark = when (appearance) {
        "dark" -> true
        "light" -> false
        else -> systemDark
    }
    val colors = if (dark) EthosDarkColors else EthosLightColors
    val rtl = language == "العربية" || language == "Arabic" || language == "ar"

    val materialColors = if (dark) {
        darkColorScheme(
            primary = colors.darkButton,
            onPrimary = colors.darkButtonText,
            background = colors.bg,
            onBackground = colors.text,
            surface = colors.surface,
            onSurface = colors.text,
            outline = colors.border,
            error = colors.danger,
        )
    } else {
        lightColorScheme(
            primary = colors.darkButton,
            onPrimary = colors.darkButtonText,
            background = colors.bg,
            onBackground = colors.text,
            surface = colors.surface,
            onSurface = colors.text,
            outline = colors.border,
            error = colors.danger,
        )
    }

    val typography = Typography(
        bodyLarge = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Normal,
            fontSize = 15.sp,
            lineHeight = 24.sp,
        ),
        bodyMedium = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Normal,
            fontSize = 14.sp,
            lineHeight = 21.sp,
        ),
        titleLarge = TextStyle(
            fontFamily = FontFamily.Default,
            fontWeight = FontWeight.Bold,
            fontSize = 20.sp,
            lineHeight = 26.sp,
        ),
    )

    val direction = if (rtl) LayoutDirection.Rtl else LayoutDirection.Ltr
    CompositionLocalProvider(
        LocalEthosColors provides colors,
        LocalLayoutDirection provides direction,
    ) {
        MaterialTheme(
            colorScheme = materialColors,
            typography = typography,
            content = content,
        )
    }
}
