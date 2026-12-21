package ai.ethos.agent.ui.screens

import android.content.Intent
import android.speech.RecognizerIntent
import android.app.Activity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Extension
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import ai.ethos.agent.ui.ChatMessage
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import ai.ethos.agent.data.bool
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.PillLightButton
import ai.ethos.agent.ui.components.RowDivider
import ai.ethos.agent.ui.components.MarkdownText
import ai.ethos.agent.ui.theme.LocalEthosColors
import java.util.Locale
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

@Composable
fun ChatScreen(
    state: EthosUiState,
    onBack: () -> Unit,
    onSend: (String) -> Unit,
    onStop: () -> Unit,
    onOpenUsage: () -> Unit,
    onComingSoon: (String) -> Unit,
    onChooseModel: (String) -> Unit,
    onDiscoverModels: (String, String, String) -> Unit,
    onChooseCustomModel: (String, String, String, String, String) -> Unit,
    onNewTask: () -> Unit,
    onOpenFiles: () -> Unit,
    onOpenScheduled: () -> Unit,
    onOpenConnectors: () -> Unit,
    onRenameTask: (String) -> Unit,
    onToggleTaskFlag: (String) -> Unit,
    onQuoteTask: () -> Unit,
    onDeleteTask: () -> Unit,
    onLoadProjects: () -> Unit,
    onAssignProject: (String) -> Unit,
    onCreateProject: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var input by remember(state.activeConversationId) { mutableStateOf(state.composerDraft) }
    var previewOpen by remember { mutableStateOf(false) }
    var modelOpen by remember { mutableStateOf(false) }
    var optionsOpen by remember { mutableStateOf(false) }
    var renameOpen by remember { mutableStateOf(false) }
    var deleteOpen by remember { mutableStateOf(false) }
    var projectOpen by remember { mutableStateOf(false) }
    var createProjectOpen by remember { mutableStateOf(false) }
    var taskName by remember(state.sessionMeta) { mutableStateOf(state.sessionMeta?.str("title").orEmpty()) }
    val clipboard = LocalClipboardManager.current
    val voiceLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
            if (spoken.isNotBlank()) input = listOf(input.trim(), spoken.trim()).filter(String::isNotBlank).joinToString(" ")
        }
    }
    val listState = rememberLazyListState()
    val lastContentLength = state.chatMessages.lastOrNull()?.content?.length ?: 0

    LaunchedEffect(state.chatMessages.size, lastContentLength, state.isStreaming) {
        if (state.chatMessages.isNotEmpty()) {
            listState.scrollToItem(state.chatMessages.lastIndex)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.bg),
    ) {
        // Header matching the web top bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(52.dp)
                .padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                EthosIconButton(
                    icon = Icons.Default.ArrowBack,
                    contentDescription = "All Tasks",
                    onClick = onBack,
                )
                Spacer(Modifier.width(10.dp))
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(10.dp))
                        .clickable { modelOpen = true }
                        .padding(horizontal = 6.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = state.modelLabel,
                        color = colors.text,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.width(2.dp))
                    Icon(
                        imageVector = Icons.Default.KeyboardArrowDown,
                        contentDescription = null,
                        tint = colors.text,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                EthosIconButton(
                    icon = Icons.Default.Share,
                    contentDescription = "Share & Collaborate",
                    onClick = {
                        clipboard.setText(androidx.compose.ui.text.AnnotatedString(state.chatMessages.joinToString("\n\n") { "${if (it.role == "user") "You" else "Ethos"}: ${it.content}" }))
                        onComingSoon("Conversation copied")
                    },
                )
                Spacer(Modifier.width(4.dp))
                EthosIconButton(
                    icon = Icons.Default.Star,
                    contentDescription = "Usage & Cost",
                    onClick = onOpenUsage,
                )
                Spacer(Modifier.width(4.dp))
                EthosIconButton(
                    icon = Icons.Default.MoreVert,
                    contentDescription = "Task Options",
                    onClick = { optionsOpen = true },
                )
            }
        }

        val taskTitle = state.sessionMeta?.str("title").orEmpty()
        val taskProject = state.sessionMeta?.str("project_name").orEmpty()
        val taskPinned = state.sessionMeta?.bool("pinned") == true
        val taskStarred = state.sessionMeta?.bool("starred") == true
        val taskArchived = state.sessionMeta?.bool("archived") == true
        if (taskTitle.isNotBlank() || taskProject.isNotBlank() || taskPinned || taskStarred || taskArchived) {
            Row(
                Modifier.fillMaxWidth().padding(start = 58.dp, end = 16.dp, bottom = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(7.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(taskTitle.ifBlank { "Active Task" }, color = colors.muted, fontSize = 11.sp, maxLines = 1, modifier = Modifier.weight(1f))
                listOfNotNull(taskProject.takeIf(String::isNotBlank), "Pinned".takeIf { taskPinned }, "★ Favorite".takeIf { taskStarred }, "Archived".takeIf { taskArchived }).forEach { tag ->
                    Text(tag, color = colors.muted, fontSize = 9.sp, modifier = Modifier.clip(RoundedCornerShape(7.dp)).background(colors.inputBg).padding(horizontal = 6.dp, vertical = 3.dp))
                }
            }
        }

        // Feed
        if (state.chatMessages.isEmpty()) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .padding(horizontal = 24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                val arabic = state.language == "العربية" || state.language == "Arabic" || state.language == "ar"
                Text(
                    text = if (arabic) "ماذا يمكنني أن أفعل لك؟" else "What can I do for you?",
                    color = colors.text,
                    fontFamily = FontFamily.Serif,
                    fontSize = 28.sp,
                    fontWeight = FontWeight.Medium,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(20.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
                ) {
                    listOf("Build website", "Analyze data", "Wide research").forEach { suggestion ->
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(14.dp))
                                .border(1.dp, colors.border, RoundedCornerShape(14.dp))
                                .clickable {
                                    input = suggestion
                                    onSend(suggestion)
                                    input = ""
                                }
                                .padding(horizontal = 12.dp, vertical = 10.dp),
                        ) {
                            Text(suggestion, color = colors.muted, fontSize = 12.5.sp)
                        }
                    }
                }
            }
        } else {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
                contentPadding = PaddingValues(start = 14.dp, end = 14.dp, top = 14.dp, bottom = 24.dp),
                verticalArrangement = Arrangement.spacedBy(18.dp),
            ) {
                items(state.chatMessages, key = { it.id }) { message ->
                    MessageBubble(message = message, state = state)
                }
            }
        }

        if (state.isStreaming && (state.executionIntro.isNotBlank() || state.executionDraft.isNotBlank() || state.executionSteps.isNotEmpty())) {
            ExecutionCard(
                state = state,
                onOpenPreview = { previewOpen = true },
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp),
            )
        }
        state.livePreview?.takeIf { it.title.isNotBlank() || it.path.isNotBlank() || it.url.isNotBlank() }?.let { preview ->
            if (state.isStreaming) {
                LivePreviewBar(preview = preview, onClick = { previewOpen = true }, modifier = Modifier.padding(horizontal = 14.dp, vertical = 3.dp))
            }
        }

        // Floating pill composer
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .imePadding()
                .padding(start = 14.dp, end = 14.dp, top = 6.dp, bottom = 16.dp),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(26.dp))
                    .background(colors.surface)
                    .border(1.dp, colors.softBorder, RoundedCornerShape(26.dp))
                    .padding(start = 18.dp, end = 14.dp, top = 14.dp, bottom = 12.dp),
            ) {
                if (state.executionIntro.isNotBlank() && state.isStreaming) {
                    Text(state.executionIntro, color = colors.muted, fontSize = 12.sp, lineHeight = 17.sp, modifier = Modifier.padding(bottom = 8.dp))
                }
                Box(modifier = Modifier.fillMaxWidth()) {
                    if (input.isEmpty()) {
                        Text(
                            text = "Message Ethos...",
                            color = colors.muted.copy(alpha = 0.75f),
                            fontSize = 15.sp,
                        )
                    }
                    BasicTextField(
                        value = input,
                        onValueChange = { input = it },
                        enabled = !state.isStreaming,
                        textStyle = TextStyle(color = colors.text, fontSize = 15.sp, lineHeight = 22.sp),
                        cursorBrush = SolidColor(colors.blue),
                        maxLines = 5,
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 26.dp, max = 140.dp),
                    )
                }
                Spacer(Modifier.height(10.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ComposerToolButton(Icons.Default.Add, "Add to chat") { onOpenFiles() }
                        ComposerToolButton(Icons.Default.Extension, "Connectors") { onOpenConnectors() }
                        ComposerToolButton(Icons.Default.Computer, "Execution preview") { previewOpen = true }
                        ComposerToolButton(Icons.Default.Mic, "Voice input") {
                            runCatching {
                                voiceLauncher.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (state.language == "العربية" || state.language == "Arabic" || state.language == "ar") "ar" else "en-US")
                                    putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak to Ethos")
                                })
                            }.onFailure { onComingSoon("Voice input is unavailable on this device") }
                        }
                        if (state.isStreaming) Text(state.statusText.ifBlank { "Working…" }, color = colors.muted, fontSize = 11.sp, maxLines = 1)
                    }
                    if (state.isStreaming) {
                        Box(
                            modifier = Modifier
                                .size(34.dp)
                                .clip(CircleShape)
                                .background(colors.darkButton)
                                .clickable(onClick = onStop),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Default.Close,
                                contentDescription = "Stop",
                                tint = colors.darkButtonText,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    } else {
                        val active = input.isNotBlank()
                        Box(
                            modifier = Modifier
                                .size(34.dp)
                                .clip(CircleShape)
                                .background(if (active) colors.darkButton else colors.inputBg)
                                .clickable(enabled = active) {
                                    val text = input.trim()
                                    if (text.isNotBlank()) {
                                        input = ""
                                        onSend(text)
                                    }
                                },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Default.Send,
                                contentDescription = "Send",
                                tint = if (active) colors.darkButtonText else colors.muted,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                    }
                }
            }
        }
    }
    if (previewOpen) ExecutionPreviewDialog(state = state, onClose = { previewOpen = false })
    if (modelOpen) ModelPickerDialog(
        state = state,
        selected = state.modelLabel,
        onSelect = { mode -> modelOpen = false; onChooseModel(mode) },
        onDiscover = onDiscoverModels,
        onChooseCustom = { provider, baseUrl, key, model, name ->
            modelOpen = false
            onChooseCustomModel(provider, baseUrl, key, model, name)
        },
        onClose = { modelOpen = false },
    )
    if (optionsOpen) TaskOptionsDialog(
        state = state,
        onClose = { optionsOpen = false },
        onNewTask = { optionsOpen = false; onNewTask() },
        onFiles = { optionsOpen = false; onOpenFiles() },
        onScheduled = { optionsOpen = false; onOpenScheduled() },
        onUsage = { optionsOpen = false; onOpenUsage() },
        onRename = { optionsOpen = false; taskName = state.sessionMeta?.str("title").orEmpty(); renameOpen = true },
        onPin = { optionsOpen = false; onToggleTaskFlag("pinned") },
        onStar = { optionsOpen = false; onToggleTaskFlag("starred") },
        onArchive = { optionsOpen = false; onToggleTaskFlag("archived") },
        onQuote = { optionsOpen = false; onQuoteTask() },
        onDelete = { optionsOpen = false; deleteOpen = true },
        onProject = { optionsOpen = false; onLoadProjects(); projectOpen = true },
        onCopy = {
            optionsOpen = false
            val base = if (state.serverMode == "local") "http://127.0.0.1:18180" else state.remoteUrl.trimEnd('/')
            val link = "$base/?session=${java.net.URLEncoder.encode(state.activeConversationId, "UTF-8")}"
            clipboard.setText(androidx.compose.ui.text.AnnotatedString(link))
            onComingSoon("Task link copied")
        },
    )
    if (renameOpen) TaskRenameDialog(
        initial = taskName,
        onClose = { renameOpen = false },
        onSave = { value -> renameOpen = false; onRenameTask(value) },
    )
    if (deleteOpen) ConfirmTaskDeleteDialog(
        onClose = { deleteOpen = false },
        onDelete = { deleteOpen = false; onDeleteTask() },
    )
    if (projectOpen) ProjectPickerDialog(
        state = state,
        onClose = { projectOpen = false },
        onAssign = { id -> projectOpen = false; onAssignProject(id) },
        onCreate = { projectOpen = false; createProjectOpen = true },
    )
    if (createProjectOpen) TaskRenameDialog(
        initial = "",
        title = "Create project",
        onClose = { createProjectOpen = false },
        onSave = { name -> createProjectOpen = false; onCreateProject(name) },
    )
}

@Composable
private fun MessageBubble(message: ChatMessage, state: EthosUiState) {
    val colors = LocalEthosColors.current
    if (message.role == "user") {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End,
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(0.84f)
                    .clip(RoundedCornerShape(16.dp))
                    .background(colors.surface)
                    .border(1.dp, colors.softBorder, RoundedCornerShape(16.dp))
                    .padding(horizontal = 16.dp, vertical = 11.dp),
            ) {
                MarkdownText(message.content, baseFontSize = 15)
            }
        }
    } else {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = "Ethos",
                    color = colors.muted,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                )
                if (message.streaming) {
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = state.statusText.ifBlank { "Thinking" },
                        color = colors.muted,
                        fontSize = 11.sp,
                    )
                }
            }
            if (message.content.isNotBlank()) {
                Spacer(Modifier.height(6.dp))
                MarkdownText(message.content, streaming = message.streaming, baseFontSize = 15)
            } else if (message.streaming) {
                Spacer(Modifier.height(6.dp))
                Text(
                    text = state.statusText.ifBlank { "Thinking…" },
                    color = colors.muted,
                    fontSize = 14.sp,
                )
            }
            if (!message.streaming && message.id == state.chatMessages.lastOrNull { it.role == "assistant" }?.id) {
                state.chatArtifacts.forEach { artifact ->
                    ChatArtifactCard(artifact = artifact, state = state)
                }
            }
        }
    }
}

@Composable
private fun ChatArtifactCard(artifact: JsonObject, state: EthosUiState) {
    val colors = LocalEthosColors.current
    val uriHandler = LocalUriHandler.current
    val file = artifact.obj("file")
    val site = artifact.obj("site")
    val name = file?.str("caption").orEmpty().ifBlank { file?.str("file_name").orEmpty() }
        .ifBlank { file?.str("path").orEmpty().substringAfterLast('/') }
        .ifBlank { site?.str("title").orEmpty().ifBlank { "Preview" } }
    val base = if (state.serverMode == "local") "http://127.0.0.1:18180" else state.remoteUrl.trimEnd('/')
    val download = file?.str("download_url").orEmpty()
    val target = when {
        file != null && download.startsWith("http") -> download
        file != null -> "$base/api/files/download?name=${java.net.URLEncoder.encode(file.str("path").ifBlank { file.str("file_name") }, "UTF-8")}&conversation_id=${java.net.URLEncoder.encode(state.activeConversationId, "UTF-8")}"
        else -> site?.str("public_url").orEmpty().ifBlank { site?.str("entry_url").orEmpty() }
    }
    Row(
        Modifier.fillMaxWidth().padding(top = 9.dp).clip(RoundedCornerShape(13.dp)).background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(13.dp)).clickable {
                if (target.startsWith("http")) runCatching { uriHandler.openUri(target) }
            }.padding(11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(if (file != null) "▤" else "↗", color = colors.blue, fontSize = 19.sp)
        Column(Modifier.weight(1f).padding(start = 9.dp)) {
            Text(name, color = colors.text, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
            Text(if (file != null) "File artifact · tap to open" else "Website preview · tap to open", color = colors.muted, fontSize = 10.sp)
        }
        Text("Open", color = colors.blue, fontSize = 11.sp)
    }
}

@Composable
private fun ComposerToolButton(icon: androidx.compose.ui.graphics.vector.ImageVector, description: String, onClick: () -> Unit) {
    val colors = LocalEthosColors.current
    Box(
        modifier = Modifier.size(30.dp).clip(CircleShape).clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, description, tint = colors.muted, modifier = Modifier.size(17.dp))
    }
}

@Composable
private fun ExecutionCard(state: EthosUiState, onOpenPreview: () -> Unit, modifier: Modifier = Modifier) {
    val colors = LocalEthosColors.current
    var expanded by remember { mutableStateOf(false) }
    Column(
        modifier = modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(16.dp)).clickable { expanded = !expanded }.padding(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            Box(Modifier.size(8.dp).clip(CircleShape).background(colors.blue))
            Text(state.statusText.ifBlank { "Working on your task" }, color = colors.text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text(if (expanded) "⌃" else "⌄", color = colors.muted, fontSize = 16.sp)
        }
        if (state.executionSteps.isNotEmpty()) {
            val done = state.executionSteps.count { it.state == "completed" }
            Text("${state.executionSteps.size} steps${if (done > 0) " · $done completed" else ""}", color = colors.muted, fontSize = 11.sp, modifier = Modifier.padding(start = 17.dp, top = 3.dp))
        }
        if (expanded) {
            if (state.executionIntro.isNotBlank()) Text(state.executionIntro, color = colors.muted, fontSize = 12.sp, lineHeight = 17.sp, modifier = Modifier.padding(top = 8.dp))
            state.executionSteps.takeLast(8).forEach { step ->
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.Top) {
                    Text(stepGlyph(step.state), color = if (step.state == "failed") Color(0xFFDC2626) else colors.blue, fontSize = 12.sp, modifier = Modifier.width(18.dp))
                    Column {
                        Text(step.label, color = colors.text, fontSize = 12.sp, lineHeight = 17.sp)
                        if (step.preview.isNotBlank()) Text(step.preview, color = colors.muted, fontSize = 11.sp, maxLines = 2)
                    }
                }
            }
            if (state.executionDraft.isNotBlank()) Text(state.executionDraft, color = colors.muted, fontSize = 12.sp, maxLines = 3, modifier = Modifier.padding(start = 18.dp, top = 7.dp))
            if (state.livePreview != null) Text("Open live execution preview  ↗", color = colors.blue, fontSize = 12.sp, modifier = Modifier.clickable(onClick = onOpenPreview).padding(start = 18.dp, top = 8.dp))
        }
    }
}

private fun stepGlyph(state: String): String = when (state) {
    "completed" -> "✓"
    "failed" -> "!"
    "stopped" -> "Ⅱ"
    "running" -> "◌"
    else -> "·"
}

@Composable
private fun LivePreviewBar(preview: ai.ethos.agent.ui.ChatLivePreview, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val colors = LocalEthosColors.current
    Row(
        modifier = modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp)).background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(13.dp)).clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Default.Computer, null, tint = colors.blue, modifier = Modifier.size(18.dp))
        Column(Modifier.weight(1f).padding(start = 9.dp)) {
            Text(preview.title.ifBlank { preview.path.ifBlank { preview.url.ifBlank { "Live execution" } } }, color = colors.text, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1)
            Text(preview.status.replaceFirstChar { it.uppercase() }, color = colors.muted, fontSize = 10.sp, maxLines = 1)
        }
        Text("Preview  ↗", color = colors.blue, fontSize = 11.sp)
    }
}

@Composable
private fun ExecutionPreviewDialog(state: EthosUiState, onClose: () -> Unit) {
    val colors = LocalEthosColors.current
    val preview = state.livePreview
    Dialog(onDismissRequest = onClose) {
        Column(
            Modifier.fillMaxWidth().heightIn(max = 620.dp).clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(16.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Execution preview", color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                EthosIconButton(Icons.Default.Close, "Close preview", onClose)
            }
            preview?.let {
                Text(it.title.ifBlank { it.path.ifBlank { it.url.ifBlank { it.tab.replaceFirstChar(Char::uppercase) } } }, color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp, bottom = 10.dp))
                val body = it.output.ifBlank { it.content.ifBlank { it.text.ifBlank { it.command.ifBlank { it.url } } } }
                if (body.isNotBlank()) {
                    Box(Modifier.fillMaxWidth().weight(1f, fill = false).clip(RoundedCornerShape(12.dp)).background(colors.inputBg).padding(12.dp)) {
                        Text(body.take(10000), color = colors.text, fontFamily = FontFamily.Monospace, fontSize = 12.sp, lineHeight = 17.sp)
                    }
                } else Text("Waiting for the next execution update…", color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(vertical = 24.dp))
            } ?: Text("Execution details appear here while Ethos is working.", color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(vertical = 24.dp))
            if (state.executionSteps.isNotEmpty()) {
                Text("Steps", color = colors.text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 12.dp, bottom = 5.dp))
                state.executionSteps.takeLast(10).forEach { step ->
                    Text("${stepGlyph(step.state)}  ${step.label}", color = colors.muted, fontSize = 11.sp, modifier = Modifier.padding(vertical = 3.dp))
                }
            }
        }
    }
}

@Composable
private fun ModelPickerDialog(
    state: EthosUiState,
    selected: String,
    onSelect: (String) -> Unit,
    onDiscover: (String, String, String) -> Unit,
    onChooseCustom: (String, String, String, String, String) -> Unit,
    onClose: () -> Unit,
) {
    val colors = LocalEthosColors.current
    var provider by remember { mutableStateOf("openai") }
    var displayName by remember { mutableStateOf("") }
    var baseUrl by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    var modelId by remember { mutableStateOf("") }
    var discoveredFor by remember { mutableStateOf("") }
    val currentTarget = "$provider|${baseUrl.trim()}|${apiKey.trim()}"
    val options = listOf(
        Triple("max", "Ethos Max", "Deep reflection and verification for complex tasks."),
        Triple("standard", "Ethos Standard", "Versatile for coding, research, and files."),
        Triple("lite", "Ethos Lite", "Fast and lightweight for everyday tasks."),
    )
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().heightIn(max = 680.dp).verticalScroll(rememberScrollState()).clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(16.dp)) {
            Text("Choose a model", color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 10.dp))
            options.forEach { (mode, title, description) ->
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp)).clickable { onSelect(mode) }.padding(vertical = 11.dp, horizontal = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(title, color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                        Text(description, color = colors.muted, fontSize = 11.sp, lineHeight = 15.sp, modifier = Modifier.padding(top = 3.dp))
                    }
                    if (selected == title) Text("✓", color = colors.blue, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                }
                RowDivider()
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                listOf("openai" to "OpenAI compatible", "litellm" to "LiteLLM", "gemini" to "Gemini", "ollama" to "Ollama").forEach { (id, title) ->
                    Text(
                        title,
                        color = if (provider == id) colors.darkButtonText else colors.muted,
                        fontSize = 10.sp,
                        modifier = Modifier.weight(1f).clip(RoundedCornerShape(9.dp))
                            .background(if (provider == id) colors.darkButton else colors.inputBg)
                            .clickable {
                                if (provider != id) {
                                    provider = id
                                    modelId = ""
                                    discoveredFor = ""
                                }
                            }
                            .padding(horizontal = 5.dp, vertical = 9.dp),
                        textAlign = TextAlign.Center,
                    )
                }
            }
            Text("Custom provider", color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 13.dp, bottom = 7.dp))
            ModelInput("Provider name (optional)", displayName, { displayName = it }, colors)
            ModelInput("Base URL", baseUrl, { baseUrl = it }, colors, hint = providerHint(provider))
            ModelInput("API key (leave blank if not required)", apiKey, { apiKey = it }, colors, secret = true)
            ModelInput("Model ID", modelId, { modelId = it }, colors, hint = "You can type an ID if listing is unavailable")
            if (state.modelDiscoveryError != null && discoveredFor == currentTarget) {
                Text(state.modelDiscoveryError, color = colors.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 6.dp))
            }
            state.discoveredModels.takeIf { discoveredFor == currentTarget }.orEmpty().take(30).forEach { model ->
                Text(model, color = colors.text, fontSize = 12.sp,
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { modelId = model }.padding(horizontal = 9.dp, vertical = 7.dp))
            }
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillLightButton(
                    if (state.discoveringModels) "Loading…" else "Load models",
                    {
                        discoveredFor = currentTarget
                        onDiscover(provider, baseUrl, apiKey)
                    },
                    Modifier.weight(1f),
                    enabled = !state.discoveringModels && baseUrl.isNotBlank(),
                )
                PillDarkButton(
                    "Use model",
                    { onChooseCustom(provider, baseUrl, apiKey, modelId, displayName) },
                    Modifier.weight(1f),
                    enabled = baseUrl.isNotBlank() && modelId.isNotBlank(),
                )
            }
            PillLightButton("Close", onClose, Modifier.fillMaxWidth().padding(top = 8.dp))
        }
    }
}

@Composable
private fun ModelInput(
    label: String,
    value: String,
    onValueChange: (String) -> Unit,
    colors: ai.ethos.agent.ui.theme.EthosColors,
    hint: String = "",
    secret: Boolean = false,
) {
    Column(Modifier.fillMaxWidth().padding(top = 6.dp)) {
        Text(label, color = colors.muted, fontSize = 10.sp, modifier = Modifier.padding(bottom = 3.dp))
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            singleLine = true,
            visualTransformation = if (secret) PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None,
            textStyle = TextStyle(color = colors.text, fontSize = 12.sp),
            decorationBox = { inner ->
                Box {
                    if (value.isEmpty()) Text(hint.ifBlank { label }, color = colors.muted, fontSize = 12.sp)
                    inner()
                }
            },
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(9.dp)).background(colors.inputBg).padding(horizontal = 10.dp, vertical = 10.dp),
        )
    }
}

private fun providerHint(provider: String): String = when (provider) {
    "gemini" -> "https://generativelanguage.googleapis.com/v1beta"
    "ollama" -> "http://localhost:11434/v1"
    else -> "https://api.openai.com/v1"
}

@Composable
private fun TaskOptionsDialog(
    state: EthosUiState,
    onClose: () -> Unit,
    onNewTask: () -> Unit,
    onFiles: () -> Unit,
    onScheduled: () -> Unit,
    onUsage: () -> Unit,
    onRename: () -> Unit,
    onPin: () -> Unit,
    onStar: () -> Unit,
    onArchive: () -> Unit,
    onQuote: () -> Unit,
    onDelete: () -> Unit,
    onProject: () -> Unit,
    onCopy: () -> Unit,
) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(16.dp)) {
            Text("Task options", color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 8.dp))
            listOf(
                "Add to project" to onProject,
                "Copy task link" to onCopy,
                "Rename" to onRename,
                "New task" to onNewTask,
                "View all files" to onFiles,
                "Schedule task" to onScheduled,
                "Usage & cost" to onUsage,
                (if (state.sessionMeta?.bool("pinned") == true) "Unpin" else "Pin") to onPin,
                (if (state.sessionMeta?.bool("starred") == true) "Remove favorite" else "Favorite") to onStar,
                (if (state.sessionMeta?.bool("archived") == true) "Unarchive" else "Archive") to onArchive,
                "Quote in new task" to onQuote,
                "Delete task" to onDelete,
            ).forEach { (label, action) ->
                Text(label, color = colors.text, fontSize = 14.sp, modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable(onClick = action).padding(horizontal = 10.dp, vertical = 13.dp))
                RowDivider()
            }
            PillDarkButton("Close", onClose, Modifier.padding(top = 10.dp))
        }
    }
}

@Composable
private fun TaskRenameDialog(initial: String, title: String = "Rename task", onClose: () -> Unit, onSave: (String) -> Unit) {
    val colors = LocalEthosColors.current
    var value by remember(initial) { mutableStateOf(initial) }
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(18.dp)) {
            Text(title, color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(12.dp))
            BasicTextField(
                value = value,
                onValueChange = { value = it },
                singleLine = true,
                textStyle = TextStyle(color = colors.text, fontSize = 14.sp),
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(colors.inputBg).padding(13.dp),
            )
            Row(Modifier.fillMaxWidth().padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillLightButton("Cancel", onClose, Modifier.weight(1f))
                PillDarkButton("Save", { onSave(value) }, Modifier.weight(1f), enabled = value.isNotBlank())
            }
        }
    }
}

@Composable
private fun ProjectPickerDialog(state: EthosUiState, onClose: () -> Unit, onAssign: (String) -> Unit, onCreate: () -> Unit) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(16.dp)) {
            Text("Add to project", color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Text("No project", color = colors.muted, fontSize = 13.sp,
                modifier = Modifier.fillMaxWidth().clickable { onAssign("") }.padding(vertical = 11.dp))
            state.projects.forEach { project ->
                val id = project.str("id")
                val name = project.str("name")
                Text(name, color = colors.text, fontSize = 14.sp,
                    modifier = Modifier.fillMaxWidth().clickable { onAssign(id) }.padding(vertical = 11.dp))
                RowDivider()
            }
            if (state.projects.isEmpty()) Text("There are no projects yet.", color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(vertical = 8.dp))
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillLightButton("Close", onClose, Modifier.weight(1f))
                PillDarkButton("Create new", onCreate, Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ConfirmTaskDeleteDialog(onClose: () -> Unit, onDelete: () -> Unit) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(18.dp)) {
            Text("Delete this task?", color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Text("The task will be removed from your history.", color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp))
            Row(Modifier.fillMaxWidth().padding(top = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillLightButton("Cancel", onClose, Modifier.weight(1f))
                PillDarkButton("Delete", onDelete, Modifier.weight(1f))
            }
        }
    }
}

@Composable
fun UsageDialog(
    state: EthosUiState,
    onClose: () -> Unit,
    onRate: (Int) -> Unit,
) {
    val colors = LocalEthosColors.current
    val usage = state.usage
    val pages = usage?.get("pages_viewed")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val commands = usage?.get("commands_run")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val apiCalled = usage?.get("api_called")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val files = usage?.get("files_created")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val tokens = usage?.get("total_tokens")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val cost = usage?.get("estimated_cost_usd")?.let { (it as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull() } ?: 0.0
    val seconds = usage?.get("time_worked_sec")?.let { (it as? JsonPrimitive)?.contentOrNull } ?: "0"
    val rating = usage?.get("rating")?.let { (it as? JsonPrimitive)?.contentOrNull?.toIntOrNull() } ?: 0

    Dialog(onDismissRequest = onClose) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(22.dp))
                .background(colors.surface)
                .padding(20.dp),
        ) {
            Text(
                text = "Usage & Cost",
                color = colors.text,
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold,
            )
            Spacer(Modifier.height(12.dp))
            UsageRow("Pages viewed", pages)
            UsageRow("Commands run", commands)
            UsageRow("API called", apiCalled)
            UsageRow("Files created", files)
            UsageRow("Tokens / Cost", "$tokens tokens (\$${String.format(Locale.US, "%.4f", cost)})")
            UsageRow("Time worked", "${seconds}s")
            Spacer(Modifier.height(10.dp))
            RowDivider()
            Spacer(Modifier.height(14.dp))
            Text("Rate this task", color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                for (i in 1..5) {
                    Icon(
                        imageVector = Icons.Default.Star,
                        contentDescription = "Rate $i",
                        tint = if (i <= rating) Color(0xFFEAB308) else colors.muted.copy(alpha = 0.5f),
                        modifier = Modifier
                            .size(30.dp)
                            .clip(CircleShape)
                            .clickable { onRate(i) }
                            .padding(3.dp),
                    )
                }
            }
            Spacer(Modifier.height(16.dp))
            PillDarkButton(text = "Close", onClick = onClose)
        }
    }
}

@Composable
private fun UsageRow(label: String, value: String) {
    val colors = LocalEthosColors.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 6.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(label, color = colors.muted, fontSize = 13.5.sp)
        Text(value, color = colors.text, fontSize = 13.5.sp, fontWeight = FontWeight.Medium)
    }
}
