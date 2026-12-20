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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.Face
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.ThumbUp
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.components.CardGroup
import ai.ethos.agent.ui.components.CardRow
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.PillLightButton
import ai.ethos.agent.ui.components.ProfileAvatar
import ai.ethos.agent.ui.components.RowDivider
import ai.ethos.agent.ui.components.parseHexColor
import ai.ethos.agent.ui.theme.LocalEthosColors

private data class ProfileMenuItem(
    val title: String,
    val icon: ImageVector? = null,
    val trailing: String? = null,
    val onClick: (() -> Unit)? = null,
)

@Composable
fun ProfileScreen(
    state: EthosUiState,
    onBack: () -> Unit,
    onLogout: () -> Unit,
    onOpenUsage: () -> Unit,
    onToggleLanguage: () -> Unit,
    onCycleAppearance: () -> Unit,
    onComingSoon: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var logoutConfirm by remember { mutableStateOf(false) }

    val appearanceLabel = when (state.appearance) {
        "dark" -> "Dark mode"
        "system" -> "Follow system"
        else -> "Light mode"
    }
    val name = state.profileName.ifBlank { "Account" }
    val letter = name.take(1).uppercase().ifBlank { "A" }

    fun soon(label: String): () -> Unit = { onComingSoon("$label is coming in the next parity milestone.") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(54.dp)
                .padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            EthosIconButton(
                icon = Icons.Default.ArrowBack,
                contentDescription = "Back",
                onClick = onBack,
            )
            Text(
                text = "Ethos",
                color = colors.text,
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold,
            )
            EthosIconButton(
                icon = Icons.Default.Notifications,
                contentDescription = "Activity & Alerts",
                onClick = soon("Activity & Alerts"),
            )
        }

        Column(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(start = 16.dp, end = 16.dp, bottom = 40.dp),
        ) {
            // Identity card
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(18.dp))
                    .background(colors.surface)
                    .border(1.dp, colors.softBorder, RoundedCornerShape(18.dp))
                    .clickable(onClick = soon("Account"))
                    .padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    ProfileAvatar(
                        letter = letter,
                        color = parseHexColor(state.avatarColor),
                        size = 46.dp,
                        fontSize = 18,
                    )
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text(
                            text = name,
                            color = colors.text,
                            fontSize = 16.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            text = "Personal",
                            color = colors.muted,
                            fontSize = 13.sp,
                        )
                    }
                }
                Text("›", color = colors.muted, fontSize = 22.sp)
            }

            Spacer(Modifier.height(14.dp))

            // Plan & usage
            CardGroup {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = state.planLabel,
                        color = colors.text,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(colors.darkButton)
                            .clickable(onClick = soon("Switch Model"))
                            .padding(horizontal = 14.dp, vertical = 7.dp),
                    ) {
                        Text(
                            text = "Switch Model",
                            color = colors.darkButtonText,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
                RowDivider()
                CardRow(
                    title = "Tokens Used",
                    icon = Icons.Default.Star,
                    trailingText = state.tokensText,
                    showChevron = true,
                    onClick = onOpenUsage,
                )
            }

            Spacer(Modifier.height(14.dp))

            // Core agent systems
            CardGroup {
                MenuRows(
                    items = listOf(
                        ProfileMenuItem("Scheduled tasks", Icons.Default.DateRange, onClick = soon("Scheduled tasks")),
                        ProfileMenuItem("Knowledge", Icons.Default.Edit, onClick = soon("Knowledge")),
                        ProfileMenuItem("Mail Ethos", Icons.Default.Email, onClick = soon("Mail Ethos")),
                        ProfileMenuItem("Data controls", Icons.Default.List, onClick = soon("Data controls")),
                        ProfileMenuItem("Cloud Browser", Icons.Default.Share, onClick = soon("Cloud Browser")),
                        ProfileMenuItem("Skills", Icons.Default.Settings, onClick = soon("Skills")),
                        ProfileMenuItem("Connectors", Icons.Default.Lock, onClick = soon("Connectors")),
                        ProfileMenuItem("Integrations", Icons.Default.Build, onClick = soon("Integrations")),
                        ProfileMenuItem("Evaluation & Training Data", Icons.Default.Info, onClick = soon("Evaluation & Training Data")),
                    ),
                )
            }

            Spacer(Modifier.height(14.dp))

            // Channels & devices
            CardGroup {
                MenuRows(
                    items = listOf(
                        ProfileMenuItem("Email", Icons.Default.Email, onClick = soon("Email")),
                        ProfileMenuItem("Phone", Icons.Default.Phone, onClick = soon("Phone")),
                        ProfileMenuItem("My computer", Icons.Default.Home, onClick = soon("My computer")),
                        ProfileMenuItem("Wallet", Icons.Default.Favorite, onClick = soon("Wallet")),
                    ),
                )
            }

            Spacer(Modifier.height(14.dp))

            // Preferences
            CardGroup {
                MenuRows(
                    items = listOf(
                        ProfileMenuItem("Account", Icons.Default.Person, onClick = soon("Account")),
                        ProfileMenuItem("Language", Icons.Default.Info, trailing = state.language, onClick = onToggleLanguage),
                        ProfileMenuItem("Appearance", Icons.Default.Star, trailing = appearanceLabel, onClick = onCycleAppearance),
                        ProfileMenuItem("Voice input dictionary", Icons.Default.Send, onClick = soon("Voice input dictionary")),
                        ProfileMenuItem("Clear cache", Icons.Default.Delete, trailing = "0 entries", onClick = soon("Clear cache")),
                    ),
                )
            }

            Spacer(Modifier.height(14.dp))

            // Info & version
            CardGroup {
                MenuRows(
                    items = listOf(
                        ProfileMenuItem("Rate this app", Icons.Default.Favorite, onClick = { onComingSoon("Thanks for rating Ethos ★") }),
                        ProfileMenuItem("Get help", Icons.Default.Info, onClick = soon("Get help")),
                        ProfileMenuItem("Version", Icons.Default.Info, trailing = "Ethos v68.0"),
                    ),
                )
            }

            Spacer(Modifier.height(14.dp))

            CardGroup {
                CardRow(
                    title = "Log out",
                    icon = Icons.Default.Lock,
                    onClick = { logoutConfirm = true },
                )
            }
        }
    }

    if (logoutConfirm) {
        Dialog(onDismissRequest = { logoutConfirm = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(22.dp))
                    .background(colors.surface)
                    .padding(20.dp),
            ) {
                Text(
                    text = "Are you sure to log out?",
                    color = colors.text,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(10.dp))
                Text(
                    text = "You will not lose your data if you log out. You can still log in to this account.",
                    color = colors.muted,
                    fontSize = 14.sp,
                    lineHeight = 21.sp,
                )
                Spacer(Modifier.height(18.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    PillLightButton(
                        text = "Cancel",
                        onClick = { logoutConfirm = false },
                        modifier = Modifier.weight(1f),
                    )
                    PillDarkButton(
                        text = "Log out",
                        onClick = {
                            logoutConfirm = false
                            onLogout()
                        },
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }
    }
}

@Composable
private fun MenuRows(items: List<ProfileMenuItem>) {
    items.forEachIndexed { index, item ->
        CardRow(
            title = item.title,
            icon = item.icon,
            trailingText = item.trailing,
            showChevron = item.onClick != null && item.trailing == null,
            onClick = item.onClick,
        )
        if (index != items.lastIndex) RowDivider()
    }
}
