package ai.ethos.agent.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.Face
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.TaskSummary
import ai.ethos.agent.ui.components.EmptyState
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.EthosTextField
import ai.ethos.agent.ui.components.RowDivider
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText

private data class HomeShortcut(
    val label: String,
    val icon: ImageVector,
    val subpage: String? = null,
    val opensProfile: Boolean = false,
    val opensFiles: Boolean = false,
)

@Composable
fun HomeScreen(
    state: EthosUiState,
    onOpenProfile: () -> Unit,
    onOpenTask: (TaskSummary) -> Unit,
    onCreateTask: () -> Unit,
    onOpenFiles: () -> Unit,
    onOpenSubpage: (String) -> Unit,
    onSearchTasks: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var searchOpen by remember { mutableStateOf(false) }
    var query by remember { mutableStateOf("") }
    LaunchedEffect(query) {
        delay(250)
        onSearchTasks(query)
    }

    val shortcuts = listOf(
        HomeShortcut("Models", Icons.Default.Star, subpage = "models"),
        HomeShortcut("Computers", Icons.Default.Home, subpage = "my-computer"),
        HomeShortcut("Projects", Icons.Default.List, subpage = "projects"),
        HomeShortcut("Library", Icons.Default.Menu, opensFiles = true),
        HomeShortcut("Scheduled", Icons.Default.DateRange, subpage = "scheduled"),
        HomeShortcut("Task Templates", Icons.Default.Send, subpage = "templates"),
        HomeShortcut("Connectors", Icons.Default.Build, subpage = "connectors"),
        HomeShortcut("Admin & Billing", Icons.Default.Lock, subpage = "admin-billing"),
        HomeShortcut("Account", Icons.Default.AccountCircle, opensProfile = true),
    )
    val cleanQuery = query.trim()
    val remoteResults = if (cleanQuery.isNotBlank() && state.taskSearchQuery == cleanQuery) {
        state.taskSearchResults
    } else {
        null
    }
    val filteredTasks = if (cleanQuery.isBlank()) {
        state.tasks
    } else if (remoteResults != null) {
        remoteResults
    } else {
        val tokens = cleanQuery.lowercase().split(Regex("\\s+")).filter { it.isNotBlank() }
        state.tasks.filter { task ->
            val haystack = listOf(task.title, task.sessionId, task.projectName).joinToString(" ").lowercase()
            tokens.all { haystack.contains(it) }
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        Column(modifier = Modifier.fillMaxSize()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(54.dp)
                    .padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                EthosIconButton(
                    icon = Icons.Default.Person,
                    contentDescription = "Profile & Settings",
                    onClick = onOpenProfile,
                )
                Text(text = ethosUiText("Ethos"),
                    color = colors.text,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (-0.3).sp,
                )
                EthosIconButton(
                    icon = Icons.Default.Search,
                    contentDescription = "Search tasks",
                    onClick = { searchOpen = !searchOpen },
                )
            }

            if (searchOpen) {
                Box(modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp)) {
                    EthosTextField(
                        value = query,
                        onValueChange = { query = it },
                        placeholder = "Search tasks or projects...",
                    )
                }
                Spacer(Modifier.height(8.dp))
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(start = 16.dp, end = 16.dp, top = 6.dp, bottom = 14.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                shortcuts.forEach { shortcut ->
                    Column(
                        modifier = Modifier
                            .width(104.dp)
                            .clip(RoundedCornerShape(14.dp))
                            .background(colors.surface)
                            .border(1.dp, colors.softBorder, RoundedCornerShape(14.dp))
                            .clickable {
                                when {
                                    shortcut.opensProfile -> onOpenProfile()
                                    shortcut.opensFiles -> onOpenFiles()
                                    shortcut.subpage != null -> onOpenSubpage(shortcut.subpage)
                                }
                            }
                            .padding(12.dp),
                    ) {
                        Icon(
                            imageVector = shortcut.icon,
                            contentDescription = null,
                            tint = colors.text.copy(alpha = 0.86f),
                            modifier = Modifier.size(20.dp),
                        )
                        Spacer(Modifier.height(10.dp))
                        Text(
                            text = ethosUiText(shortcut.label),
                            color = colors.text,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.SemiBold,
                            lineHeight = 16.sp,
                        )
                    }
                }
            }

            if (filteredTasks.isEmpty()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentAlignment = Alignment.Center,
                ) {
                    EmptyState(
                        icon = Icons.Default.Email,
                        title = "No tasks recorded yet",
                        subtitle = "Start a new task and Ethos will save your progress here.",
                        actionLabel = "+ Create task",
                        onAction = onCreateTask,
                    )
                }
            } else {
                LazyColumn(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 96.dp),
                ) {
                    items(filteredTasks, key = { it.sessionId }) { task ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onOpenTask(task) }
                                .padding(horizontal = 6.dp, vertical = 13.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Row(
                                modifier = Modifier.weight(1f),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Icon(
                                    imageVector = Icons.Default.Email,
                                    contentDescription = null,
                                    tint = colors.muted,
                                    modifier = Modifier.size(19.dp),
                                )
                                Spacer(Modifier.width(12.dp))
                                Text(
                                    text = task.title,
                                    color = colors.text,
                                    fontSize = 14.5.sp,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            val trailing = task.projectName.ifBlank { if (task.starred) "★" else "" }
                            if (trailing.isNotBlank()) {
                                Spacer(Modifier.width(10.dp))
                                Text(text = trailing, color = colors.muted, fontSize = 12.sp)
                            }
                        }
                        RowDivider()
                    }
                }
            }
        }

        // New task FAB
        Box(
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(end = 20.dp, bottom = 22.dp)
                .size(56.dp)
                .clip(CircleShape)
                .background(colors.darkButton)
                .clickable(onClick = onCreateTask),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = Icons.Default.Add,
                contentDescription = "Create task",
                tint = colors.darkButtonText,
                modifier = Modifier.size(26.dp),
            )
        }
    }
}
