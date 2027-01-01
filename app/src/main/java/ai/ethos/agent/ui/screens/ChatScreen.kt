package ai.ethos.agent.ui.screens

import android.content.Intent
import android.provider.OpenableColumns
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.app.Activity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.CallSplit
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.FileDownload
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.OpenInNew
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material.icons.outlined.StarBorder
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Extension
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import coil.compose.AsyncImage
import ai.ethos.agent.ui.ChatMessage
import ai.ethos.agent.ui.ChatExecutionStep
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.PendingConfirmation
import ai.ethos.agent.ui.ResumableTask
import ai.ethos.agent.ui.chatDisplayGroups
import ai.ethos.agent.ui.executionSummary
import ai.ethos.agent.ui.formatExecutionDuration
import ai.ethos.agent.ui.localizedStepDescription
import ai.ethos.agent.data.arr
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import ai.ethos.agent.data.bool
import ai.ethos.agent.data.long
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.PillLightButton
import ai.ethos.agent.ui.components.RowDivider
import ai.ethos.agent.ui.components.MarkdownText
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText
import java.util.Locale
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.coroutines.delay

@Composable
fun ChatScreen(
    state: EthosUiState,
    onBack: () -> Unit,
    onSend: (String) -> Unit,
    onSteer: (String) -> Unit,
    onDraftChange: (String) -> Unit,
    onStop: () -> Unit,
    onRemoveQueued: (Int) -> Unit,
    onUpdateQueued: (Int, String) -> Unit,
    onOpenUsage: () -> Unit,
    onToast: (String) -> Unit,
    onChooseModel: (String) -> Unit,
    onDiscoverModels: (String, String, String) -> Unit,
    onChooseCustomModel: (String, String, String, String, String) -> Unit,
    onStopPreview: (String) -> Unit,
    onRate: (Int) -> Unit,
    onNewTask: () -> Unit,
    onOpenFiles: () -> Unit,
    onAttachFile: (String, ByteArray) -> Unit,
    onOpenScheduled: () -> Unit,
    onOpenConnectors: () -> Unit,
    onCopyShareLink: () -> Unit,
    onRenameTask: (String) -> Unit,
    onToggleTaskFlag: (String) -> Unit,
    onQuoteTask: () -> Unit,
    onDeleteTask: () -> Unit,
    onLoadProjects: () -> Unit,
    onAssignProject: (String) -> Unit,
    onCreateProject: (String) -> Unit,
    onResumeTask: (String) -> Unit = {},
    onConfirmTool: (Boolean) -> Unit = {},
) {
    val colors = LocalEthosColors.current
    var input by remember(state.activeConversationId) { mutableStateOf(state.composerDraft) }
    var previewOpen by remember { mutableStateOf(false) }
    var modelOpen by remember { mutableStateOf(false) }
    var computerFocusId by remember { mutableStateOf<String?>(null) }
    var computerTimeline by remember { mutableStateOf(emptyList<ai.ethos.agent.ui.ChatTimelineEntry>()) }
    var optionsOpen by remember { mutableStateOf(false) }
    var renameOpen by remember { mutableStateOf(false) }
    var deleteOpen by remember { mutableStateOf(false) }
    var projectOpen by remember { mutableStateOf(false) }
    var createProjectOpen by remember { mutableStateOf(false) }
    var sendOptionsOpen by remember { mutableStateOf(false) }
    var sendOptionsMessage by remember { mutableStateOf("") }
    var taskName by remember(state.sessionMeta) { mutableStateOf(state.sessionMeta?.str("title").orEmpty()) }
    val context = LocalContext.current
    var textToSpeech by remember { mutableStateOf<TextToSpeech?>(null) }
    DisposableEffect(context) {
        val speech = TextToSpeech(context) { }
        textToSpeech = speech
        onDispose {
            textToSpeech = null
            speech.shutdown()
        }
    }
    LaunchedEffect(state.composerDraft) {
        if (input != state.composerDraft) input = state.composerDraft
    }
    val voiceLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val spoken = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
            if (spoken.isNotBlank()) {
                input = listOf(input.trim(), spoken.trim()).filter(String::isNotBlank).joinToString(" ")
                onDraftChange(input)
            }
        }
    }
    val filePicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            runCatching {
                val resolver = context.contentResolver
                var name = "attachment"
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (index >= 0) name = cursor.getString(index) ?: name
                    }
                }
                val bytes = resolver.openInputStream(uri)?.use { it.readBytes() } ?: ByteArray(0)
                onAttachFile(name, bytes)
            }.onFailure { onToast("Could not read selected file") }
        }
    }
    val listState = rememberLazyListState()
    val lastContentLength = state.chatMessages.lastOrNull()?.content?.length ?: 0

    LaunchedEffect(state.chatMessages.size, lastContentLength, state.isStreaming) {
        if (state.chatMessages.isNotEmpty()) {
            listState.scrollToItem(state.chatMessages.lastIndex)
        }
    }

    fun submitComposer() {
        val text = input.trim()
        if (text.isBlank()) return
        input = ""
        onDraftChange("")
        if (state.isStreaming) {
            sendOptionsMessage = text
            sendOptionsOpen = true
        } else onSend(text)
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
                    icon = Icons.AutoMirrored.Filled.ArrowBack,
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
                    contentDescription = "Share conversation",
                    onClick = {
                        val conversation = state.chatMessages.joinToString("\n\n") {
                            "${if (it.role == "user") "You" else "Ethos"}: ${it.content}"
                        }
                        if (conversation.isBlank()) {
                            onToast("Nothing to share yet")
                        } else {
                            val sendIntent = Intent(Intent.ACTION_SEND).apply {
                                type = "text/plain"
                                putExtra(Intent.EXTRA_TEXT, conversation)
                            }
                            context.startActivity(Intent.createChooser(sendIntent, null))
                        }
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
                itemsIndexed(state.chatMessages, key = { _, message -> message.id }) { index, message ->
                    val prompt = state.chatMessages.take(index).lastOrNull { it.role == "user" }?.content.orEmpty()
                    MessageBubble(
                        message = message,
                        state = state,
                        onOpenComputer = { timeline, id -> computerTimeline = timeline; computerFocusId = id; previewOpen = true },
                        onStopPreview = onStopPreview,
                        onRate = onRate,
                        onRetry = { if (prompt.isNotBlank()) onSend(prompt) },
                        onBranch = onQuoteTask,
                        onSpeak = { text -> textToSpeech?.speak(text, TextToSpeech.QUEUE_FLUSH, null, message.id) },
                    )
                }
            }
        }

        state.queuedMessages.forEachIndexed { index, queued ->
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 2.dp).clip(RoundedCornerShape(10.dp))
                    .background(colors.inputBg).padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(ethosUiText("Queued"), color = colors.blue, fontSize = 10.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.width(8.dp))
                BasicTextField(
                    value = queued,
                    onValueChange = { onUpdateQueued(index, it) },
                    textStyle = TextStyle(color = colors.text, fontSize = 12.sp),
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                Text(ethosUiText("×"), color = colors.text, fontSize = 18.sp, modifier = Modifier.clickable { onRemoveQueued(index) }.padding(horizontal = 4.dp).padding(start = 8.dp))
            }
        }

        state.livePreview?.takeIf { it.title.isNotBlank() || it.path.isNotBlank() || it.url.isNotBlank() }?.let { preview ->
            if (state.isStreaming) {
                LivePreviewBar(preview = preview, onClick = {
                    computerTimeline = state.chatMessages.lastOrNull { it.role == "assistant" }?.timeline.orEmpty()
                    computerFocusId = null
                    previewOpen = true
                }, modifier = Modifier.padding(horizontal = 14.dp, vertical = 3.dp))
            }
        }

        state.currentPlan?.let { plan ->
            PlanProgressCard(plan = plan, modifier = Modifier.padding(horizontal = 14.dp, vertical = 3.dp))
        }

        if (state.resumableTasks.isNotEmpty()) {
            ResumableTasksBanner(
                tasks = state.resumableTasks,
                enabled = !state.isStreaming,
                onResumeTask = onResumeTask,
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 3.dp),
            )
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
                Box(modifier = Modifier.fillMaxWidth()) {
                    if (input.isEmpty()) {
                        Text(text = ethosUiText("Message Ethos..."),
                            color = colors.muted,
                            fontSize = 15.sp,
                        )
                    }
                    BasicTextField(
                        value = input,
                        enabled = true,
                        onValueChange = { value -> input = value; onDraftChange(value) },
                        textStyle = TextStyle(color = colors.text.copy(alpha = 1f), fontSize = 15.sp, lineHeight = 22.sp),
                        cursorBrush = SolidColor(colors.blue),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                        keyboardActions = KeyboardActions(onSend = { submitComposer() }),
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
                        ComposerToolButton(Icons.Default.Add, "Add to chat") {
                            runCatching { filePicker.launch(arrayOf("*/*")) }
                                .onFailure { onToast("File picker is unavailable") }
                        }
                        ComposerToolButton(Icons.Default.Extension, "Connectors") { onOpenConnectors() }
                        ComposerToolButton(Icons.Default.Computer, "Execution preview") {
                            computerTimeline = state.chatMessages.lastOrNull { it.role == "assistant" }?.timeline.orEmpty()
                            computerFocusId = null
                            previewOpen = true
                        }
                        ComposerToolButton(Icons.Default.Mic, "Voice input") {
                            runCatching {
                                voiceLauncher.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, if (state.language == "العربية" || state.language == "Arabic" || state.language == "ar") "ar" else "en-US")
                                    putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak to Ethos")
                                })
                            }.onFailure { onToast("Voice input is unavailable on this device") }
                        }
                        if (state.isStreaming) Text(state.statusText.ifBlank { "Working…" }, color = colors.muted, fontSize = 11.sp, maxLines = 1)
                    }
                    val showStop = state.isStreaming && input.isBlank()
                    val canSend = input.isNotBlank()
                    Box(
                        modifier = Modifier.size(34.dp).clip(CircleShape)
                            .background(if (showStop || canSend) colors.darkButton else colors.inputBg)
                            .clickable(enabled = showStop || canSend) {
                                if (showStop) onStop() else submitComposer()
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = if (showStop) Icons.Default.Close else Icons.Default.Send,
                            contentDescription = if (showStop) "Stop current task" else "Send",
                            tint = if (showStop || canSend) colors.darkButtonText else colors.muted,
                            modifier = Modifier.size(if (showStop) 18.dp else 17.dp),
                        )
                    }
                }
            }
        }
    }
    if (sendOptionsOpen) {
        val arabic = state.language == "العربية" || state.language == "Arabic" || state.language == "ar"
        AlertDialog(
            onDismissRequest = {
                sendOptionsOpen = false
                input = sendOptionsMessage
                onDraftChange(sendOptionsMessage)
            },
            title = { Text(if (arabic) "كيف تريد من Ethos التعامل مع الرسالة؟" else "How should Ethos handle this message?") },
            text = { Text(if (arabic) "المهمة الحالية ما زالت تعمل. يمكنك توجيهها الآن أو وضع الرسالة في الانتظار حتى تنتهي." else "The current task is still running. Redirect it now or queue this message for after it finishes.") },
            confirmButton = {
                TextButton(onClick = {
                    val text = sendOptionsMessage
                    sendOptionsOpen = false
                    sendOptionsMessage = ""
                    onSteer(text)
                }) { Text(if (arabic) "إيقاف وتوجيه" else "Interrupt & steer") }
            },
            dismissButton = {
                Row {
                    TextButton(onClick = {
                        val text = sendOptionsMessage
                        sendOptionsOpen = false
                        sendOptionsMessage = ""
                        onSend(text)
                    }) { Text(if (arabic) "إرسال بعد انتهاء المهمة" else "Queue after task") }
                    TextButton(onClick = {
                        sendOptionsOpen = false
                        input = sendOptionsMessage
                        onDraftChange(sendOptionsMessage)
                    }) { Text(if (arabic) "إلغاء" else "Cancel") }
                }
            },
        )
    }
    if (previewOpen) ExecutionPreviewDialog(state = state, timeline = computerTimeline, focusId = computerFocusId, onClose = { previewOpen = false })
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
            onCopyShareLink()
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
    state.pendingConfirmation?.let { pending ->
        PendingConfirmationDialog(
            pending = pending,
            busy = state.confirmingConfirmationId == pending.id,
            onConfirmTool = onConfirmTool,
        )
    }
}

@Composable
private fun PlanProgressCard(plan: JsonObject, modifier: Modifier = Modifier) {
    val colors = LocalEthosColors.current
    val goal = plan.str("goal").trim()
    val steps = plan.arr("steps").orEmpty().mapNotNull { it as? JsonObject }
    val total = steps.size
    val completed = steps.count { it.str("status") == "completed" }
    val current = steps.firstOrNull { it.str("status") == "in_progress" }
        ?: steps.firstOrNull { it.str("status") in listOf("pending", "failed", "blocked") }
    val currentText = current?.let { step ->
        val id = step.str("step_id")
        val title = step.str("title")
        listOf(if (id.isNotBlank()) "#$id" else "", title)
            .filter { it.isNotBlank() }
            .joinToString(" ")
    }.orEmpty()
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(14.dp))
            .padding(horizontal = 12.dp, vertical = 9.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(ethosUiText("Plan in progress"), color = colors.blue, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            if (total > 0) {
                Text("$completed/$total ${ethosUiText("Completed")}", color = colors.muted, fontSize = 11.sp)
            }
        }
        if (goal.isNotBlank()) {
            Spacer(Modifier.height(3.dp))
            Text(
                goal,
                color = colors.text,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 2,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            )
        }
        if (currentText.isNotBlank()) {
            Spacer(Modifier.height(2.dp))
            Text(
                "${ethosUiText("Current step")}: $currentText",
                color = colors.muted,
                fontSize = 11.sp,
                maxLines = 1,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ResumableTasksBanner(
    tasks: List<ResumableTask>,
    enabled: Boolean,
    onResumeTask: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = LocalEthosColors.current
    val stepsRemainingLabel = ethosUiText("steps remaining")
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(14.dp))
            .padding(horizontal = 12.dp, vertical = 9.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(ethosUiText("Resumable tasks"), color = colors.text, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
        tasks.forEach { task ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        task.goal.ifBlank { task.sessionId },
                        color = colors.text,
                        fontSize = 12.sp,
                        maxLines = 1,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                    )
                    val meta = listOfNotNull(
                        "${task.remainingSteps} $stepsRemainingLabel".takeIf { task.remainingSteps > 0 },
                        task.savedAt.takeIf { it.isNotBlank() },
                    ).joinToString(" · ")
                    if (meta.isNotBlank()) {
                        Text(
                            meta,
                            color = colors.muted,
                            fontSize = 10.5.sp,
                            maxLines = 1,
                            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                        )
                    }
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(9.dp))
                        .background(if (enabled) colors.darkButton else colors.inputBg)
                        .clickable(enabled = enabled) { onResumeTask(task.sessionId) }
                        .padding(horizontal = 10.dp, vertical = 7.dp),
                ) {
                    Text(
                        ethosUiText("Resume task"),
                        color = if (enabled) colors.darkButtonText else colors.muted,
                        fontSize = 11.5.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}

@Composable
private fun PendingConfirmationDialog(
    pending: PendingConfirmation,
    busy: Boolean,
    onConfirmTool: (Boolean) -> Unit,
) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = {}) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(20.dp))
                .background(colors.surface)
                .padding(18.dp),
        ) {
            Text(ethosUiText("Approve tool"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(6.dp))
            Text(ethosUiText("This action requires your approval."), color = colors.muted, fontSize = 13.sp, lineHeight = 18.sp)
            if (pending.tool.isNotBlank()) {
                Spacer(Modifier.height(12.dp))
                Text(ethosUiText("Tool"), color = colors.muted, fontSize = 10.sp, fontWeight = FontWeight.SemiBold)
                Text(
                    pending.tool,
                    color = colors.text,
                    fontSize = 13.sp,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier.padding(top = 3.dp),
                )
            }
            if (pending.reason.isNotBlank()) {
                Spacer(Modifier.height(10.dp))
                Text(ethosUiText("Reason"), color = colors.muted, fontSize = 10.sp, fontWeight = FontWeight.SemiBold)
                Text(
                    pending.reason,
                    color = colors.text,
                    fontSize = 13.sp,
                    lineHeight = 18.sp,
                    modifier = Modifier.padding(top = 3.dp),
                )
            }
            if (pending.argumentsSummary.isNotBlank()) {
                Spacer(Modifier.height(10.dp))
                Text(ethosUiText("Arguments"), color = colors.muted, fontSize = 10.sp, fontWeight = FontWeight.SemiBold)
                Box(
                    Modifier
                        .fillMaxWidth()
                        .padding(top = 4.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(colors.inputBg)
                        .padding(10.dp),
                ) {
                    Text(
                        pending.argumentsSummary,
                        color = colors.text,
                        fontFamily = FontFamily.Monospace,
                        fontSize = 10.5.sp,
                        lineHeight = 15.sp,
                    )
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth().padding(top = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                PillLightButton("Deny", { onConfirmTool(false) }, Modifier.weight(1f), enabled = !busy)
                PillDarkButton("Approve tool", { onConfirmTool(true) }, Modifier.weight(1f), enabled = !busy)
            }
        }
    }
}

@Composable
private fun MessageBubble(
    message: ChatMessage,
    state: EthosUiState,
    onOpenComputer: (List<ai.ethos.agent.ui.ChatTimelineEntry>, String?) -> Unit,
    onStopPreview: (String) -> Unit,
    onRate: (Int) -> Unit,
    onRetry: () -> Unit,
    onBranch: () -> Unit,
    onSpeak: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    val groups = chatDisplayGroups(message.timeline)
    var expandedStepGroups by remember(message.id) {
        mutableStateOf(groups.mapIndexedNotNull { index, group -> index.takeIf { group.firstOrNull()?.type == "step" } }.toSet())
    }
    LaunchedEffect(message.id, groups.size, message.streaming) {
        if (message.streaming) {
            expandedStepGroups = expandedStepGroups + groups.mapIndexedNotNull { index, group ->
                index.takeIf { group.firstOrNull()?.type == "step" }
            }
        }
    }
    var selectedRating by remember(message.id) { mutableStateOf(0) }
    val arabic = state.language == "العربية" || state.language == "Arabic" || state.language == "ar"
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
                EthosBrandMark(22.dp, colors)
                Spacer(Modifier.width(7.dp))
                Text(text = ethosUiText("Ethos"),
                    color = colors.text,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
            val hasSteps = groups.any { it.firstOrNull()?.type == "step" }
            if (hasSteps && (message.startedAtMs > 0L || message.durationMs > 0L || message.streaming)) {
                ExecutionDurationLine(message, arabic, colors)
            }
            groups.forEachIndexed { groupIndex, group ->
                if (group.firstOrNull()?.type == "step") {
                    val steps = group.mapNotNull { it.step }
                    val expanded = groupIndex in expandedStepGroups
                    Row(
                        Modifier.fillMaxWidth().padding(top = 7.dp).clickable {
                            expandedStepGroups = if (expanded) expandedStepGroups - groupIndex else expandedStepGroups + groupIndex
                        }.padding(vertical = 3.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            executionSummary(steps, arabic).ifBlank { if (arabic) "خطوات التنفيذ" else "Execution steps" },
                            color = colors.muted,
                            fontSize = 14.5.sp,
                            lineHeight = 21.sp,
                            textAlign = if (arabic) TextAlign.End else TextAlign.Start,
                            modifier = Modifier.weight(1f),
                        )
                        Icon(Icons.Default.KeyboardArrowDown, contentDescription = null, tint = colors.muted, modifier = Modifier.size(21.dp))
                    }
                    if (expanded) steps.forEach { step -> ExecutionStepRow(step, colors) { onOpenComputer(message.timeline, it) } }
                } else group.forEach { entry -> when (entry.type) {
                    "intro" -> if (entry.text.isNotBlank()) {
                        Text(entry.text, color = colors.text, fontSize = 14.5.sp, lineHeight = 22.sp, modifier = Modifier.padding(top = 7.dp))
                    }
                    "progress_note" -> if (entry.text.isNotBlank()) {
                        Text(entry.text, color = colors.text, fontSize = 14.5.sp, lineHeight = 22.sp, modifier = Modifier.padding(top = 7.dp))
                    }
                    "preview" -> entry.preview?.let { preview ->
                        if (preview.output.isNotBlank() || preview.content.isNotBlank() || preview.text.isNotBlank()) {
                            Text(
                                preview.output.ifBlank { preview.content.ifBlank { preview.text } }.take(900),
                                color = colors.muted,
                                fontFamily = FontFamily.Monospace,
                                fontSize = 10.sp,
                                lineHeight = 14.sp,
                                modifier = Modifier.fillMaxWidth().padding(start = 19.dp, top = 4.dp).clip(RoundedCornerShape(8.dp)).background(colors.inputBg).padding(8.dp),
                            )
                        }
                    }
                    else -> if (entry.text.isNotBlank()) Text(entry.text, color = colors.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 5.dp))
                } }
            }
            val bodyText = message.content.ifBlank { if (message.streaming) message.draft else "" }
            if (bodyText.isNotBlank()) {
                Spacer(Modifier.height(6.dp))
                SelectionContainer {
                    MarkdownText(
                        bodyText,
                        streaming = message.streaming && message.content.isBlank(),
                        baseFontSize = 15,
                        linkResolver = { raw -> resolveChatLink(raw, state) },
                    )
                }
            }
            if (message.streaming) {
                Spacer(Modifier.height(8.dp))
                val hasActiveStep = groups.any { group ->
                    group.any { entry -> entry.step?.state == "preparing" || entry.step?.state == "running" }
                }
                val activityLabel = when {
                    hasActiveStep -> if (arabic) "جارٍ العمل" else "Working"
                    else -> if (arabic) "جارٍ التفكير" else "Thinking"
                }
                ThinkingStatus(activityLabel, colors)
            }
            message.artifacts.forEach { artifact -> ChatArtifactCard(artifact = artifact, state = state, onStopPreview = onStopPreview) }
            if (!message.streaming && message.content.isNotBlank()) {
                Row(Modifier.fillMaxWidth().padding(top = 9.dp), verticalAlignment = Alignment.CenterVertically) {
                    val clipboard = LocalClipboardManager.current
                    var copied by remember(message.id) { mutableStateOf(false) }
                    LaunchedEffect(copied) {
                        if (copied) { delay(1500); copied = false }
                    }
                    FooterIcon(
                        if (copied) Icons.Default.Check else Icons.Default.ContentCopy,
                        if (copied) (if (arabic) "تم النسخ" else "Copied") else (if (arabic) "نسخ الرد" else "Copy response"),
                        colors,
                    ) {
                        clipboard.setText(androidx.compose.ui.text.AnnotatedString(message.content))
                        copied = true
                    }
                    FooterIcon(Icons.Default.VolumeUp, "Listen to response", colors) { onSpeak(message.content) }
                    FooterIcon(Icons.Default.CallSplit, "Continue in a new task", colors, onBranch)
                    FooterIcon(Icons.Default.Refresh, "Regenerate response", colors, onRetry)
                    Spacer(Modifier.weight(1f))
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(1.dp)) {
                        (1..5).forEach { rating ->
                            Icon(
                                imageVector = if (rating <= selectedRating) Icons.Default.Star else Icons.Outlined.StarBorder,
                                contentDescription = "Rate $rating out of 5",
                                tint = if (rating <= selectedRating) Color(0xFFEAB308) else Color(0xFFD4D4D8),
                                modifier = Modifier.size(19.dp).clickable { selectedRating = rating; onRate(rating) }.padding(1.dp),
                            )
                        }
                    }
                }
                Row(
                    Modifier.fillMaxWidth().padding(top = 5.dp).border(width = 0.5.dp, color = colors.border, shape = RoundedCornerShape(0.dp)).padding(top = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    Icon(if (message.outcome == "completed") Icons.Default.Check else Icons.Default.Close,
                        contentDescription = null,
                        tint = if (message.outcome == "completed") colors.green else if (message.outcome == "failed") colors.danger else colors.muted,
                        modifier = Modifier.size(16.dp))
                    Text(
                        when (message.outcome) { "failed" -> "Failed"; "stopped" -> "Stopped"; else -> "Done" },
                        color = if (message.outcome == "completed") colors.green else if (message.outcome == "failed") colors.danger else colors.muted,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}

@Composable
private fun EthosBrandMark(size: androidx.compose.ui.unit.Dp, colors: ai.ethos.agent.ui.theme.EthosColors) {
    Canvas(Modifier.size(size)) {
        val s = this.size.minDimension
        drawCircle(color = colors.text, radius = s / 2f)
        val fill = colors.surface
        val left = s * 0.33f
        val right = s * 0.67f
        val top = s * 0.30f
        val bottom = s * 0.70f
        val thickness = s * 0.10f
        drawRect(fill, Offset(left, top), Size(thickness, bottom - top))
        drawRect(fill, Offset(left, top), Size(right - left, thickness))
        drawRect(fill, Offset(left, (top + bottom - thickness) / 2f), Size((right - left) * 0.78f, thickness))
        drawRect(fill, Offset(left, bottom - thickness), Size(right - left, thickness))
    }
}

internal fun resolveChatLink(raw: String, state: EthosUiState): String? {
    var href = raw.trim().trim('<', '>')
    if (href.isBlank()) return null
    if (href.startsWith("sandbox:", ignoreCase = true)) href = href.substring(8)
    val base = (if (state.serverMode == "local") "http://127.0.0.1:18180" else state.remoteUrl).trimEnd('/')
    val conversation = java.net.URLEncoder.encode(state.activeConversationId, "UTF-8")
    fun download(name: String): String =
        "$base/api/files/download?name=${java.net.URLEncoder.encode(name.removePrefix("./"), "UTF-8")}&conversation_id=$conversation"
    return when {
        href.startsWith("http://", ignoreCase = true) || href.startsWith("https://", ignoreCase = true) || href.startsWith("mailto:", ignoreCase = true) -> href
        href.startsWith("/mnt/data/") -> download(href.removePrefix("/mnt/data/"))
        href.startsWith("/") && base.isNotBlank() -> base + href
        !href.contains("://") && !href.startsWith("#") && !href.startsWith("mailto:") &&
            (href.contains('/') || Regex("\\.[A-Za-z0-9]{1,8}$").containsMatchIn(href)) && base.isNotBlank() -> download(href)
        else -> null
    }
}

@Composable
private fun ThinkingStatus(label: String, colors: ai.ethos.agent.ui.theme.EthosColors) {
    val transition = rememberInfiniteTransition(label = "thinking orb")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(2200, easing = LinearEasing), RepeatMode.Restart),
        label = "thinking rotation",
    )
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
        Canvas(Modifier.size(12.dp).graphicsLayer { rotationZ = phase }) {
            drawCircle(
                brush = Brush.linearGradient(
                    colors = listOf(Color(0xFFBAE6FD), Color(0xFF38BDF8), Color(0xFF2563EB), Color(0xFF4F46E5), Color(0xFF60A5FA)),
                    start = Offset.Zero,
                    end = Offset(size.width, size.height),
                ),
            )
        }
        Text(label, color = colors.muted, fontSize = 12.sp, fontWeight = FontWeight.Medium)
    }
}

@Composable
private fun FooterIcon(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    colors: ai.ethos.agent.ui.theme.EthosColors,
    onClick: () -> Unit,
) {
    Box(
        Modifier.size(28.dp).clip(RoundedCornerShape(8.dp)).clickable(onClick = onClick).padding(6.dp),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = description, tint = colors.muted, modifier = Modifier.size(15.dp))
    }
}

@Composable
private fun ExecutionDurationLine(message: ChatMessage, arabic: Boolean, colors: ai.ethos.agent.ui.theme.EthosColors) {
    var now by remember(message.id, message.streaming, message.finishedAtMs) { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(message.id, message.streaming, message.finishedAtMs) {
        if (message.streaming) {
            while (true) {
                now = System.currentTimeMillis()
                delay(1000)
            }
        } else if (message.finishedAtMs > 0L) {
            now = message.finishedAtMs
        }
    }
    val elapsed = when {
        message.durationMs > 0L -> message.durationMs
        message.startedAtMs > 0L && message.streaming -> (now - message.startedAtMs).coerceAtLeast(0L)
        message.startedAtMs > 0L && message.finishedAtMs > 0L -> (message.finishedAtMs - message.startedAtMs).coerceAtLeast(0L)
        else -> 0L
    }
    Text(
        text = formatExecutionDuration(elapsed, arabic, working = message.streaming && message.durationMs <= 0L),
        color = colors.muted,
        fontSize = 15.sp,
        lineHeight = 22.sp,
        textAlign = if (arabic) TextAlign.End else TextAlign.Start,
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
    )
}

@Composable
private fun ExecutionStepRow(step: ChatExecutionStep, colors: ai.ethos.agent.ui.theme.EthosColors, onOpenComputer: (String?) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(top = 7.dp).clickable { onOpenComputer(step.callId) },
        verticalAlignment = Alignment.Top,
    ) {
        Box(
            Modifier.size(23.dp).clip(RoundedCornerShape(6.dp)).border(1.dp, colors.border, RoundedCornerShape(6.dp)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(stepIcon(step.tool), contentDescription = null, tint = if (step.state == "failed") colors.danger else colors.muted, modifier = Modifier.size(15.dp))
        }
        Text(
            localizedStepDescription(step, LocalLayoutDirection.current == androidx.compose.ui.unit.LayoutDirection.Rtl),
            color = colors.muted,
            fontSize = 14.5.sp,
            lineHeight = 21.sp,
            maxLines = 1,
            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            textAlign = TextAlign.Start,
            modifier = Modifier.weight(1f).padding(start = 9.dp),
        )
    }
}

private fun stepIcon(tool: String): androidx.compose.ui.graphics.vector.ImageVector = when {
    listOf("write", "edit", "patch").any { it in tool } -> Icons.Default.Edit
    listOf("read", "file", "parse").any { it in tool } -> Icons.Default.Description
    listOf("search", "browse", "crawl").any { it in tool } -> Icons.Default.Search
    listOf("run", "python", "linux", "command").any { it in tool } -> Icons.Default.Build
    else -> Icons.Default.Computer
}

@Composable
private fun ChatArtifactCard(artifact: JsonObject, state: EthosUiState, onStopPreview: (String) -> Unit) {
    val colors = LocalEthosColors.current
    val uriHandler = LocalUriHandler.current
    val arabic = state.language == "العربية" || state.language == "Arabic" || state.language == "ar"
    val file = artifact.obj("file")
    val site = artifact.obj("site")
    val image = file?.str("mime_type").orEmpty().startsWith("image/")
    val name = file?.str("caption").orEmpty().ifBlank { file?.str("file_name").orEmpty() }
        .ifBlank { file?.str("path").orEmpty().substringAfterLast('/') }
        .ifBlank { site?.str("title").orEmpty().ifBlank { if (arabic) "معاينة الموقع" else "Website preview" } }
    val base = if (state.serverMode == "local") "http://127.0.0.1:18180" else state.remoteUrl.trimEnd('/')
    val download = file?.str("download_url").orEmpty()
    val target = when {
        file != null && download.startsWith("http") -> download
        file != null -> "$base/api/files/download?name=${java.net.URLEncoder.encode(file.str("path").ifBlank { file.str("file_name") }, "UTF-8")}&conversation_id=${java.net.URLEncoder.encode(state.activeConversationId, "UTF-8")}"
        else -> site?.str("public_url").orEmpty().ifBlank { site?.str("entry_url").orEmpty() }
    }
    val meta = if (file != null) {
        val kind = if (image) (if (arabic) "صورة" else "Image") else (if (arabic) "ملف" else "File")
        "$kind · ${formatArtifactSize(file.long("size"))}"
    } else if (site?.str("public_url").orEmpty().isNotBlank()) {
        if (arabic) "معاينة عامة مؤقتة" else "Temporary public preview"
    } else {
        if (arabic) "معاينة محلية" else "Local preview"
    }
    val previewId = site?.str("preview_id").orEmpty()
    val stopped = site?.bool("preview_stopped") == true
    val actionLabel = if (file != null) (if (arabic) "تنزيل" else "Download") else (if (arabic) "فتح" else "Open")
    Column(
        Modifier.fillMaxWidth().padding(top = 9.dp).clip(RoundedCornerShape(16.dp)).background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(16.dp)),
    ) {
        Row(
            Modifier.fillMaxWidth()
                .clickable(enabled = target.startsWith("http")) { runCatching { uriHandler.openUri(target) } }
                .padding(horizontal = 14.dp, vertical = 13.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                Modifier.size(46.dp).clip(RoundedCornerShape(13.dp)).background(colors.blue.copy(alpha = 0.12f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = when {
                        image -> Icons.Default.Image
                        file != null -> Icons.Default.Description
                        else -> Icons.Default.Language
                    },
                    contentDescription = null,
                    tint = colors.blue,
                    modifier = Modifier.size(24.dp),
                )
            }
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Text(name, color = colors.text, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, lineHeight = 20.sp, maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                Spacer(Modifier.height(2.dp))
                Text(meta, color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
            }
            if (target.startsWith("http")) {
                Row(
                    Modifier.padding(start = 10.dp).clip(RoundedCornerShape(999.dp)).background(colors.inputBg)
                        .clickable { runCatching { uriHandler.openUri(target) } }.padding(horizontal = 11.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(actionLabel, color = colors.text, fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                    Spacer(Modifier.width(4.dp))
                    Icon(
                        if (file != null) Icons.Default.FileDownload else Icons.Default.OpenInNew,
                        contentDescription = null,
                        tint = colors.text,
                        modifier = Modifier.size(14.dp),
                    )
                }
            }
        }
        if (image && file != null && target.startsWith("http")) {
            val previewUrl = "$base/api/files/preview?name=${java.net.URLEncoder.encode(file.str("path").ifBlank { file.str("file_name") }, "UTF-8")}&conversation_id=${java.net.URLEncoder.encode(state.activeConversationId, "UTF-8")}"
            Box(Modifier.fillMaxWidth().height(1.dp).background(colors.softBorder))
            AsyncImage(
                model = previewUrl,
                contentDescription = name,
                modifier = Modifier.padding(12.dp).widthIn(max = 260.dp).heightIn(max = 190.dp).clip(RoundedCornerShape(12.dp)),
            )
        }
        if (previewId.isNotBlank()) {
            Box(Modifier.fillMaxWidth().height(1.dp).background(colors.softBorder))
            Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp), horizontalArrangement = Arrangement.End) {
                Text(
                    if (stopped) (if (arabic) "تم إيقاف المعاينة" else "Preview stopped")
                    else (if (arabic) "إيقاف المعاينة" else "Stop preview"),
                    color = if (stopped) colors.muted else colors.blue,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.Medium,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp))
                        .clickable(enabled = !stopped) { onStopPreview(previewId) }
                        .padding(horizontal = 6.dp, vertical = 4.dp),
                )
            }
        }
    }
}

internal fun formatArtifactSize(bytes: Long): String = when {
    bytes < 1024 -> "$bytes B"
    bytes < 1024 * 1024 -> "%.2f KB".format(bytes / 1024.0)
    bytes < 1024L * 1024 * 1024 -> "%.2f MB".format(bytes / (1024.0 * 1024.0))
    else -> "%.2f GB".format(bytes / (1024.0 * 1024.0 * 1024.0))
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
            if (state.livePreview != null) Text(ethosUiText("Open live execution preview  ↗"), color = colors.blue, fontSize = 12.sp, modifier = Modifier.clickable(onClick = onOpenPreview).padding(start = 18.dp, top = 8.dp))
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
        Text(ethosUiText("Preview  ↗"), color = colors.blue, fontSize = 11.sp)
    }
}

@Composable
private fun ExecutionPreviewDialog(state: EthosUiState, timeline: List<ai.ethos.agent.ui.ChatTimelineEntry>, focusId: String?, onClose: () -> Unit) {
    val colors = LocalEthosColors.current
    val computerTimeline = remember(timeline) { timeline.filter { it.type == "step" || it.type == "preview" } }
    var timelineIndex by remember { mutableStateOf(0) }
    LaunchedEffect(computerTimeline.size, focusId) {
        timelineIndex = if (focusId == null) (computerTimeline.lastIndex).coerceAtLeast(0)
        else computerTimeline.indexOfLast { it.step?.callId == focusId }.let { if (it >= 0) it else (computerTimeline.lastIndex).coerceAtLeast(0) }
    }
    val selected = computerTimeline.getOrNull(timelineIndex)
    val preview = selected?.preview ?: state.livePreview
    val step = selected?.step
    Dialog(onDismissRequest = onClose) {
        Column(
            Modifier.fillMaxWidth().heightIn(max = 680.dp).verticalScroll(rememberScrollState()).clip(RoundedCornerShape(20.dp)).background(colors.surface).padding(16.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(ethosUiText("Ethos computer"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                EthosIconButton(Icons.Default.Close, "Close preview", onClose)
            }
            if (computerTimeline.isNotEmpty()) {
                Text(ethosUiText("Step ${timelineIndex + 1} of ${computerTimeline.size}"), color = colors.muted, fontSize = 11.sp, modifier = Modifier.padding(top = 7.dp))
                if (computerTimeline.size > 1) {
                    Slider(
                        value = timelineIndex.toFloat().coerceIn(0f, (computerTimeline.lastIndex).coerceAtLeast(0).toFloat()),
                        onValueChange = { timelineIndex = it.toInt() },
                        valueRange = 0f..computerTimeline.lastIndex.toFloat(),
                        steps = (computerTimeline.size - 2).coerceAtLeast(0),
                    )
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        PillLightButton("‹ Previous", { timelineIndex = (timelineIndex - 1).coerceAtLeast(0) }, Modifier.weight(1f), enabled = timelineIndex > 0)
                        Spacer(Modifier.width(8.dp))
                        PillDarkButton("Next ›", { timelineIndex = (timelineIndex + 1).coerceAtMost(computerTimeline.lastIndex) }, Modifier.weight(1f), enabled = timelineIndex < computerTimeline.lastIndex)
                    }
                }
            }
            if (step != null) {
                Text("${stepGlyph(step.state)}  ${step.label}", color = colors.text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 12.dp, bottom = 6.dp))
                val args = step.arguments.toString()
                Text(ethosUiText("Arguments"), color = colors.muted, fontSize = 10.sp)
                Box(Modifier.fillMaxWidth().padding(top = 4.dp).clip(RoundedCornerShape(10.dp)).background(colors.inputBg).padding(10.dp)) {
                    Text(args, color = colors.text, fontFamily = FontFamily.Monospace, fontSize = 10.sp, lineHeight = 14.sp)
                }
                if (step.preview.isNotBlank()) {
                    Text(ethosUiText("Result"), color = colors.muted, fontSize = 10.sp, modifier = Modifier.padding(top = 8.dp))
                    Text(step.preview, color = colors.text, fontSize = 11.sp, lineHeight = 16.sp, modifier = Modifier.fillMaxWidth().padding(top = 3.dp).clip(RoundedCornerShape(10.dp)).background(colors.inputBg).padding(10.dp))
                }
            }
            preview?.let {
                Text(it.title.ifBlank { it.path.ifBlank { it.url.ifBlank { it.tab.replaceFirstChar(Char::uppercase) } } }, color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp, bottom = 10.dp))
                val body = it.output.ifBlank { it.content.ifBlank { it.text.ifBlank { it.command.ifBlank { it.url } } } }
                if (it.imageDataUri.isNotBlank()) AsyncImage(model = it.imageDataUri, contentDescription = it.title, modifier = Modifier.fillMaxWidth().heightIn(max = 220.dp))
                if (it.screenshotUrl.isNotBlank()) Text(it.screenshotUrl, color = colors.blue, fontSize = 11.sp, modifier = Modifier.padding(bottom = 6.dp))
                if (body.isNotBlank()) {
                    Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(colors.inputBg).padding(12.dp)) {
                        Text(body.take(10000), color = colors.text, fontFamily = FontFamily.Monospace, fontSize = 12.sp, lineHeight = 17.sp)
                    }
                } else Text(ethosUiText("Waiting for the next execution update…"), color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(vertical = 24.dp))
            } ?: if (step == null) Text(ethosUiText("Execution details appear here while Ethos is working."), color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(vertical = 24.dp)) else Unit
        }
    }
}

@Composable
internal fun ModelPickerDialog(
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
            Text(ethosUiText("Choose a model"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 10.dp))
            options.forEach { (mode, title, description) ->
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(13.dp)).clickable { onSelect(mode) }.padding(vertical = 11.dp, horizontal = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(title, color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                        Text(description, color = colors.muted, fontSize = 11.sp, lineHeight = 15.sp, modifier = Modifier.padding(top = 3.dp))
                    }
                    if (selected == title) Text(ethosUiText("✓"), color = colors.blue, fontSize = 16.sp, fontWeight = FontWeight.Bold)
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
            Text(ethosUiText("Custom provider"), color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 13.dp, bottom = 7.dp))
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
            Text(ethosUiText("Task options"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 8.dp))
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
            Text(ethosUiText("Add to project"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Text(ethosUiText("No project"), color = colors.muted, fontSize = 13.sp,
                modifier = Modifier.fillMaxWidth().clickable { onAssign("") }.padding(vertical = 11.dp))
            state.projects.forEach { project ->
                val id = project.str("id")
                val name = project.str("name")
                Text(name, color = colors.text, fontSize = 14.sp,
                    modifier = Modifier.fillMaxWidth().clickable { onAssign(id) }.padding(vertical = 11.dp))
                RowDivider()
            }
            if (state.projects.isEmpty()) Text(ethosUiText("There are no projects yet."), color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(vertical = 8.dp))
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
            Text(ethosUiText("Delete this task?"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            Text(ethosUiText("The task will be removed from your history."), color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp))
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
            Text(text = ethosUiText("Usage & Cost"),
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
            Text(ethosUiText("Rate this task"), color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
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
