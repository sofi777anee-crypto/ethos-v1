package ai.ethos.agent.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Language
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Switch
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import ai.ethos.agent.data.arr
import ai.ethos.agent.data.bool
import ai.ethos.agent.data.int
import ai.ethos.agent.data.obj
import ai.ethos.agent.data.str
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.ProjectWorkspaceModel
import ai.ethos.agent.ui.TaskSummary
import ai.ethos.agent.BuildConfig
import ai.ethos.agent.ui.components.CardGroup
import ai.ethos.agent.ui.components.CardRow
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.EthosTextField
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.PillLightButton
import ai.ethos.agent.ui.components.ProfileAvatar
import ai.ethos.agent.ui.components.RowDivider
import ai.ethos.agent.ui.components.SegTabs
import ai.ethos.agent.ui.components.parseHexColor
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull

private data class ProfileMenuItem(
    val title: String,
    val icon: ImageVector? = null,
    val trailing: String? = null,
    val subpage: String? = null,
    val action: (() -> Unit)? = null,
)

@Composable
fun ProfileScreen(
    state: EthosUiState,
    onBack: () -> Unit,
    onOpenSubpage: (String) -> Unit,
    onCloseSubpage: () -> Unit,
    onLogout: () -> Unit,
    onDeleteAccount: () -> Unit,
    onOpenUsage: () -> Unit,
    onUpdateName: (String) -> Unit,
    onUpdateEmail: (String) -> Unit,
    onUpdatePassword: (String) -> Unit,
    onChooseModel: (String) -> Unit,
    onCreateProject: (String, String) -> Unit,
    onUpdateProject: (String, String, String) -> Unit,
    onAssignProject: (String) -> Unit,
    onDeleteProject: (String) -> Unit,
    onAddProjectMemory: (String, String) -> Unit,
    onClearProjectMemory: (String) -> Unit,
    onOpenTask: (TaskSummary) -> Unit,
    onCycleAvatar: () -> Unit,
    onSetLanguage: (String) -> Unit,
    onSetAppearance: (String) -> Unit,
    onAddVoice: (String) -> Unit,
    onRemoveVoice: (Int) -> Unit,
    onAddKnowledge: (String, String) -> Unit,
    onEditKnowledge: (Int, String, String) -> Unit,
    onDeleteKnowledge: (Int) -> Unit,
    onToggleKnowledge: (Boolean) -> Unit,
    onToggleKnowledgeItem: (Int, Boolean) -> Unit,
    onSearchKnowledge: (String) -> Unit,
    onTriggerMail: (String, String) -> Unit,
    onAddWorkflow: (String, String) -> Unit,
    onRemoveWorkflow: (Int) -> Unit,
    onAddSender: (String) -> Unit,
    onRemoveSender: (Int) -> Unit,
    onToggleSkill: (String, Boolean) -> Unit,
    onCreateSkill: (String, String) -> Unit,
    onDeleteSkill: (String) -> Unit,
    onAddConnector: (String, String, String, String) -> Unit,
    onToggleConnector: (String, Boolean) -> Unit,
    onRunDataControl: (String, String, String) -> Unit,
    onSetBudget: (Double) -> Unit,
    onProvisionCloudComputer: () -> Unit,
    onDestroyCloudComputer: () -> Unit,
    onSetCloudPersist: (Boolean) -> Unit,
    onClearBrowserCookies: () -> Unit,
    onClearCache: () -> Unit,
    onCreateScheduledTask: (String, String, String, String, Int, Boolean, Boolean) -> Unit,
    onUpdateScheduledTask: (JsonObject, String, String, String, String, Int, Boolean, Boolean) -> Unit,
    onToggleScheduledTask: (JsonObject) -> Unit,
    onRunScheduledTask: (JsonObject) -> Unit,
    onDeleteScheduledTask: (JsonObject) -> Unit,
    onOpenScheduledResult: (String, String) -> Unit,
    onComingSoon: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var logoutConfirm by remember { mutableStateOf(false) }
    var deleteConfirm by remember { mutableStateOf(false) }
    var editName by remember { mutableStateOf(false) }
    var editEmail by remember { mutableStateOf(false) }
    var addKnowledge by remember { mutableStateOf(false) }
    var editKnowledgeIndex by remember { mutableStateOf<Int?>(null) }
    var deleteKnowledgeIndex by remember { mutableStateOf<Int?>(null) }
    var deleteScheduledTarget by remember { mutableStateOf<JsonObject?>(null) }
    var addVoice by remember { mutableStateOf(false) }
    var addWorkflow by remember { mutableStateOf(false) }
    var addSender by remember { mutableStateOf(false) }
    var createSkill by remember { mutableStateOf(false) }
    var addConnector by remember { mutableStateOf(false) }
    var budgetDialog by remember { mutableStateOf(false) }
    var mailTaskDialog by remember { mutableStateOf(false) }
    var scheduledTaskDialog by remember { mutableStateOf(false) }
    var editingScheduledTask by remember { mutableStateOf<JsonObject?>(null) }
    var passwordDialog by remember { mutableStateOf(false) }
    var modelDialog by remember { mutableStateOf(false) }
    var projectDialog by remember { mutableStateOf(false) }
    var editingProject by remember { mutableStateOf<JsonObject?>(null) }
    var memoryProjectId by remember { mutableStateOf<String?>(null) }

    val name = state.profileName.ifBlank { "Account" }
    val appearanceLabel = when (state.appearance) {
        "dark" -> "Dark mode"
        "system" -> "Follow system"
        else -> "Light mode"
    }
    val subpage = state.profileSubpage

    val soon: (String) -> () -> Unit = { label -> { onComingSoon("$label is not available yet.") } }

    Column(modifier = Modifier.fillMaxSize().background(colors.bg)) {
        Row(
            modifier = Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            EthosIconButton(
                icon = Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = if (subpage.isBlank()) "Back" else "Back to profile",
                onClick = if (subpage.isBlank()) onBack else onCloseSubpage,
            )
            Text(
                text = ethosUiText(if (subpage.isBlank()) "Ethos" else subpageTitle(subpage)),
                color = colors.text,
                fontSize = if (subpage.isBlank()) 18.sp else 16.sp,
                fontWeight = FontWeight.Bold,
            )
            EthosIconButton(
                icon = if (subpage.isBlank()) Icons.Default.Notifications else Icons.Default.Info,
                contentDescription = if (subpage.isBlank()) "Activity & Alerts" else "Information",
                onClick = if (subpage.isBlank()) soon("Activity & Alerts") else { { } },
            )
        }

        if (subpage.isBlank()) {
            Column(
                modifier = Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
                    .padding(start = 16.dp, end = 16.dp, bottom = 40.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(colors.surface)
                        .border(1.dp, colors.softBorder, RoundedCornerShape(18.dp))
                        .clickable { onOpenSubpage("account") }.padding(16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        ProfileAvatar(letter = name.take(1), color = parseHexColor(state.avatarColor), size = 46.dp, fontSize = 18)
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text(name, color = colors.text, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                            Text(ethosUiText("Personal"), color = colors.muted, fontSize = 13.sp)
                        }
                    }
                    Text(ethosUiText("›"), color = colors.muted, fontSize = 22.sp)
                }

                Spacer(Modifier.height(14.dp))
                CardGroup {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(state.planLabel, color = colors.text, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                        SmallAction(ethosUiText("Switch Model")) { modelDialog = true }
                    }
                    RowDivider()
                    CardRow("Tokens Used", icon = Icons.Default.Star, trailingText = state.tokensText,
                        showChevron = true, onClick = onOpenUsage)
                }
                Spacer(Modifier.height(14.dp))

                CardGroup {
                    MenuRows(listOf(
                        ProfileMenuItem("Scheduled tasks", Icons.Default.DateRange, subpage = "scheduled"),
                        ProfileMenuItem("Projects", Icons.Default.Folder, subpage = "projects"),
                        ProfileMenuItem("Knowledge", Icons.Default.Edit, subpage = "knowledge"),
                        ProfileMenuItem("Mail Ethos", Icons.Default.Email, subpage = "mail-ethos"),
                        ProfileMenuItem("Data controls", Icons.Default.Lock, subpage = "data-controls"),
                        ProfileMenuItem("Cloud Browser", Icons.Default.Share, subpage = "cloud-browser"),
                        ProfileMenuItem("Skills", Icons.Default.Settings, subpage = "skills"),
                        ProfileMenuItem("Connectors", Icons.Default.Build, subpage = "connectors"),
                        ProfileMenuItem("Integrations", Icons.Default.Send, subpage = "integrations"),
                        ProfileMenuItem("Evaluation & Training Data", Icons.Default.Info, subpage = "eval"),
                    ), onOpenSubpage)
                }
                Spacer(Modifier.height(14.dp))

                CardGroup {
                    MenuRows(listOf(
                        ProfileMenuItem("Email", Icons.Default.Email, subpage = "email-agent"),
                        ProfileMenuItem("Phone", Icons.Default.Phone, subpage = "phone-agent"),
                        ProfileMenuItem("My computer", Icons.Default.Home, subpage = "my-computer"),
                        ProfileMenuItem("Wallet", Icons.Default.Favorite, subpage = "wallet"),
                    ), onOpenSubpage)
                }
                Spacer(Modifier.height(14.dp))

                CardGroup {
                    MenuRows(listOf(
                        ProfileMenuItem("Account", Icons.Default.Person, subpage = "account"),
                        ProfileMenuItem("Language", Icons.Default.Language, trailing = state.language, subpage = "language"),
                        ProfileMenuItem("Appearance", Icons.Default.Star, trailing = appearanceLabel, subpage = "appearance"),
                        ProfileMenuItem("Voice input dictionary", Icons.Default.Send, subpage = "voice-dict"),
                        ProfileMenuItem("Clear cache", Icons.Default.Delete, trailing = "0 entries", subpage = "clear-cache"),
                    ), onOpenSubpage)
                }
                Spacer(Modifier.height(14.dp))

                CardGroup {
                    MenuRows(listOf(
                        ProfileMenuItem("Rate this app", Icons.Default.Favorite, action = { onComingSoon("Thanks for rating Ethos ★") }),
                        ProfileMenuItem("Get help", Icons.Default.Info, subpage = "help"),
                        ProfileMenuItem("Version", Icons.Default.Info, trailing = "Ethos ${BuildConfig.VERSION_NAME}"),
                    ), onOpenSubpage)
                }
                Spacer(Modifier.height(14.dp))
                CardGroup {
                    CardRow("Log out", icon = Icons.Default.Lock, onClick = { logoutConfirm = true })
                }
            }
        } else {
            ProfileSubpage(
                state = state,
                onOpenSubpage = onOpenSubpage,
                onCloseSubpage = onCloseSubpage,
                onLogout = onLogout,
                onDeleteAccount = { deleteConfirm = true },
                onComingSoon = onComingSoon,
                onEditName = { editName = true },
                onEditEmail = { editEmail = true },
                onEditPassword = { passwordDialog = true },
                onCycleAvatar = onCycleAvatar,
                onSetLanguage = onSetLanguage,
                onSetAppearance = onSetAppearance,
                onAddVoice = { addVoice = true },
                onRemoveVoice = onRemoveVoice,
                onAddKnowledge = { addKnowledge = true },
                onEditKnowledge = { editKnowledgeIndex = it },
                onDeleteKnowledge = { deleteKnowledgeIndex = it },
                onToggleKnowledge = onToggleKnowledge,
                onToggleKnowledgeItem = onToggleKnowledgeItem,
                onSearchKnowledge = onSearchKnowledge,
                onAddWorkflow = { addWorkflow = true },
                onRemoveWorkflow = onRemoveWorkflow,
                onAddSender = { addSender = true },
                onRemoveSender = onRemoveSender,
                onOpenMailTask = { mailTaskDialog = true },
                onToggleSkill = onToggleSkill,
                onCreateSkill = { createSkill = true },
                onDeleteSkill = onDeleteSkill,
                onAddConnector = { addConnector = true },
                onToggleConnector = onToggleConnector,
                onBudget = { budgetDialog = true },
                onProvisionCloudComputer = onProvisionCloudComputer,
                onDestroyCloudComputer = onDestroyCloudComputer,
                onTriggerMail = onTriggerMail,
                onClearCache = onClearCache,
                onSetCloudPersist = onSetCloudPersist,
                onClearBrowserCookies = onClearBrowserCookies,
                onRunDataControl = onRunDataControl,
                onCreateScheduledTask = { editingScheduledTask = null; scheduledTaskDialog = true },
                onEditScheduledTask = { editingScheduledTask = it; scheduledTaskDialog = true },
                onToggleScheduledTask = onToggleScheduledTask,
                onRunScheduledTask = onRunScheduledTask,
                onDeleteScheduledTask = { deleteScheduledTarget = it },
                onOpenScheduledResult = onOpenScheduledResult,
                onCreateProject = { projectDialog = true },
                onUpdateProject = { project -> editingProject = project },
                onAssignProject = onAssignProject,
                onDeleteProject = onDeleteProject,
                onAddProjectMemory = { project -> memoryProjectId = project.str("id") },
                onClearProjectMemory = onClearProjectMemory,
                onOpenTask = onOpenTask,
            )
        }
    }

    if (logoutConfirm) {
        ConfirmDialog(
            title = "Are you sure to log out?",
            message = "You will not lose your data if you log out. You can still log in to this account.",
            confirmLabel = "Log out",
            destructive = true,
            onDismiss = { logoutConfirm = false },
            onConfirm = { logoutConfirm = false; onLogout() },
        )
    }
    if (deleteConfirm) {
        ConfirmDialog(
            title = "Delete Account",
            message = "This will delete the account and its profile data. This action cannot be undone.",
            confirmLabel = "Delete",
            destructive = true,
            onDismiss = { deleteConfirm = false },
            onConfirm = { deleteConfirm = false; onDeleteAccount() },
        )
    }
    if (editName) TextEntryDialog("Edit Name", state.profileName, "Name", onDismiss = { editName = false }) {
        editName = false; onUpdateName(it)
    }
    if (editEmail) TextEntryDialog("Edit Email", state.profileEmail, "Email", keyboard = KeyboardType.Email,
        onDismiss = { editEmail = false }) { editEmail = false; onUpdateEmail(it) }
    if (passwordDialog) TextEntryDialog(
        "Change Password", "", "New password (at least 6 characters)",
        keyboard = KeyboardType.Password,
        visualTransformation = PasswordVisualTransformation(),
        onDismiss = { passwordDialog = false },
    ) { passwordDialog = false; onUpdatePassword(it) }
    if (modelDialog) ProfileModelDialog(state.modelLabel, onClose = { modelDialog = false }) {
        modelDialog = false
        onChooseModel(it)
    }
    if (projectDialog) TwoFieldDialog(
        "Create project", "Project name", "Custom instructions (optional)",
        onDismiss = { projectDialog = false },
    ) { name, instructions ->
        projectDialog = false
        onCreateProject(name, instructions)
    }
    editingProject?.let { project ->
        TwoFieldDialog(
            "Edit project",
            "Project name",
            "Custom instructions (optional)",
            initialFirst = project.str("name"),
            initialSecond = project.str("instructions"),
            onDismiss = { editingProject = null },
        ) { name, instructions ->
            val pid = project.str("id")
            editingProject = null
            onUpdateProject(pid, name, instructions)
        }
    }
    memoryProjectId?.let { pid ->
        TextEntryDialog(
            "Add project memory", "", "Fact or note for this project",
            onDismiss = { memoryProjectId = null },
        ) { content ->
            memoryProjectId = null
            onAddProjectMemory(pid, content)
        }
    }
    if (addVoice) TextEntryDialog("Add Voice Dictionary Terms", "", "Names or terms, separated by commas", onDismiss = { addVoice = false }) {
        addVoice = false; onAddVoice(it)
    }
    if (addKnowledge) TwoFieldDialog("Add Knowledge", "Title", "Knowledge content", onDismiss = { addKnowledge = false }) { title, content ->
        addKnowledge = false; onAddKnowledge(title, content)
    }
    editKnowledgeIndex?.let { index ->
        val item = state.profileState?.obj("knowledge")?.arr("items")?.getOrNull(index) as? JsonObject
        if (item != null) TwoFieldDialog(
            "Edit Knowledge", "Title", "Knowledge content",
            initialFirst = item.str("title"), initialSecond = item.str("content"),
            onDismiss = { editKnowledgeIndex = null },
        ) { title, content ->
            editKnowledgeIndex = null; onEditKnowledge(index, title, content)
        }
    }
    if (addWorkflow) TwoFieldDialog("Add Workflow Email", "Alias (e.g. reports@example.com)", "Instruction", onDismiss = { addWorkflow = false }) { alias, instruction ->
        addWorkflow = false; onAddWorkflow(alias, instruction)
    }
    if (addSender) TextEntryDialog("Add Approved Sender", "", "sender@example.com", keyboard = KeyboardType.Email,
        onDismiss = { addSender = false }) { addSender = false; onAddSender(it) }
    if (createSkill) TwoFieldDialog("Create Personal Skill", "Skill name", "What should Ethos do?", onDismiss = { createSkill = false }) { title, desc ->
        createSkill = false; onCreateSkill(title, desc)
    }
    if (addConnector) ConnectorDialog(onDismiss = { addConnector = false }) { provider, name, endpointUrl, apiKey ->
        addConnector = false
        onAddConnector(provider, name, endpointUrl, apiKey)
    }
    if (budgetDialog) TextEntryDialog("Monthly BYOK Budget (USD)", "", "0.00", keyboard = KeyboardType.Decimal,
        onDismiss = { budgetDialog = false }) { budget -> budgetDialog = false; onSetBudget(budget.toDoubleOrNull() ?: 0.0) }
    if (mailTaskDialog) TwoFieldDialog("Send Email Task to Ethos", "Subject", "Task instructions", onDismiss = { mailTaskDialog = false }) { subject, body ->
        mailTaskDialog = false; onTriggerMail(subject, body)
    }
    if (scheduledTaskDialog) ScheduledTaskDialog(
        initial = editingScheduledTask,
        onDismiss = { scheduledTaskDialog = false; editingScheduledTask = null },
        onSave = { name, prompt, recurrence, time, weekday, neverEnds, skipConfirmations ->
            scheduledTaskDialog = false
            val existing = editingScheduledTask
            if (existing == null) {
                onCreateScheduledTask(name, prompt, recurrence, time, weekday, neverEnds, skipConfirmations)
            } else {
                onUpdateScheduledTask(existing, name, prompt, recurrence, time, weekday, neverEnds, skipConfirmations)
            }
            editingScheduledTask = null
        },
    )
    deleteScheduledTarget?.let { job ->
        ConfirmDialog(
            title = "Delete scheduled task?",
            message = "This scheduled task will be removed permanently.",
            confirmLabel = "Delete",
            destructive = true,
            onDismiss = { deleteScheduledTarget = null },
        ) {
            deleteScheduledTarget = null
            onDeleteScheduledTask(job)
        }
    }
    deleteKnowledgeIndex?.let { index ->
        ConfirmDialog(
            title = "Delete knowledge?",
            message = "This knowledge entry will no longer be used in your tasks.",
            confirmLabel = "Delete",
            destructive = true,
            onDismiss = { deleteKnowledgeIndex = null },
        ) {
            deleteKnowledgeIndex = null
            onDeleteKnowledge(index)
        }
    }
}

@Composable
private fun ColumnScope.ProfileSubpage(
    state: EthosUiState,
    onOpenSubpage: (String) -> Unit,
    onCloseSubpage: () -> Unit,
    onLogout: () -> Unit,
    onDeleteAccount: () -> Unit,
    onComingSoon: (String) -> Unit,
    onEditName: () -> Unit,
    onEditEmail: () -> Unit,
    onEditPassword: () -> Unit,
    onCycleAvatar: () -> Unit,
    onSetLanguage: (String) -> Unit,
    onSetAppearance: (String) -> Unit,
    onAddVoice: () -> Unit,
    onRemoveVoice: (Int) -> Unit,
    onAddKnowledge: () -> Unit,
    onEditKnowledge: (Int) -> Unit,
    onDeleteKnowledge: (Int) -> Unit,
    onToggleKnowledge: (Boolean) -> Unit,
    onToggleKnowledgeItem: (Int, Boolean) -> Unit,
    onSearchKnowledge: (String) -> Unit,
    onAddWorkflow: () -> Unit,
    onRemoveWorkflow: (Int) -> Unit,
    onAddSender: () -> Unit,
    onRemoveSender: (Int) -> Unit,
    onOpenMailTask: () -> Unit,
    onToggleSkill: (String, Boolean) -> Unit,
    onCreateSkill: () -> Unit,
    onDeleteSkill: (String) -> Unit,
    onAddConnector: () -> Unit,
    onToggleConnector: (String, Boolean) -> Unit,
    onBudget: () -> Unit,
    onProvisionCloudComputer: () -> Unit,
    onDestroyCloudComputer: () -> Unit,
    onTriggerMail: (String, String) -> Unit,
    onClearCache: () -> Unit,
    onSetCloudPersist: (Boolean) -> Unit,
    onClearBrowserCookies: () -> Unit,
    onRunDataControl: (String, String, String) -> Unit,
    onCreateScheduledTask: () -> Unit,
    onEditScheduledTask: (JsonObject) -> Unit,
    onToggleScheduledTask: (JsonObject) -> Unit,
    onRunScheduledTask: (JsonObject) -> Unit,
    onDeleteScheduledTask: (JsonObject) -> Unit,
    onOpenScheduledResult: (String, String) -> Unit,
    onCreateProject: () -> Unit,
    onUpdateProject: (JsonObject) -> Unit,
    onAssignProject: (String) -> Unit,
    onDeleteProject: (String) -> Unit,
    onAddProjectMemory: (JsonObject) -> Unit,
    onClearProjectMemory: (String) -> Unit,
    onOpenTask: (TaskSummary) -> Unit,
) {
    val colors = LocalEthosColors.current
    val profile = state.profileState
    val prefs = profile?.obj("preferences")
    val knowledge = profile?.obj("knowledge")
    val mail = profile?.obj("mail_ethos")
    val voice = profile?.arr("voice_dictionary").orEmpty()
    val senders = mail?.arr("approved_senders").orEmpty()
    val workflows = mail?.arr("workflows").orEmpty()
    val inbox = mail?.arr("inbox").orEmpty()
    val appearance = state.appearance

    Column(
        modifier = Modifier.fillMaxWidth().weight(1f).verticalScroll(rememberScrollState())
            .padding(start = 16.dp, end = 16.dp, bottom = 32.dp),
    ) {
        if (state.subLoading) {
            Row(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp), horizontalArrangement = Arrangement.Center) {
                CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp, color = colors.blue)
            }
        }
        if (!state.subError.isNullOrBlank()) {
            Text(state.subError, color = colors.danger, fontSize = 13.sp, modifier = Modifier.padding(vertical = 8.dp))
        }

        when (state.profileSubpage) {
            "account" -> {
                Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
                    ProfileAvatar(state.profileName.take(1), parseHexColor(state.avatarColor), size = 68.dp, fontSize = 26)
                    Spacer(Modifier.height(8.dp))
                    Text(ethosUiText("Tap to change profile picture"), color = colors.muted, fontSize = 13.sp)
                    Spacer(Modifier.height(14.dp))
                }
                CardGroup {
                    CardRow("Name\n${state.profileName}", icon = Icons.Default.Edit, showChevron = true, onClick = onEditName)
                    RowDivider()
                    CardRow("Email\n${state.profileEmail}", icon = Icons.Default.Email, showChevron = true, onClick = onEditEmail)
                    RowDivider()
                    CardRow("User ID\n${state.profileUserId}", icon = Icons.Default.AccountCircle)
                    RowDivider()
                    CardRow("Sign-in & security", icon = Icons.Default.Lock, showChevron = true,
                        onClick = onEditPassword)
                    RowDivider()
                    CardRow("Delete Account", icon = Icons.Default.Delete, titleColor = colors.danger,
                        showChevron = true, onClick = onDeleteAccount)
                }
                Spacer(Modifier.height(10.dp))
                Text(ethosUiText("Profile color"), color = colors.muted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                PillLightButton("Change profile color", onClick = onCycleAvatar)
            }
            "language" -> {
                CardGroup {
                    listOf("English", "العربية").forEachIndexed { index, lang ->
                        SelectableRow(lang, if (lang == "العربية") "Arabic" else "English", state.language == lang) { onSetLanguage(lang) }
                        if (index == 0) RowDivider()
                    }
                }
                Text(ethosUiText("More languages can be added with the full translation pass."), color = colors.muted, fontSize = 12.sp,
                    modifier = Modifier.padding(8.dp))
            }
            "appearance" -> {
                CardGroup {
                    listOf("system" to "Follow system", "light" to "Light mode", "dark" to "Dark mode").forEachIndexed { index, pair ->
                        SelectableRow(pair.second, "", appearance == pair.first) { onSetAppearance(pair.first) }
                        if (index != 2) RowDivider()
                    }
                }
            }
            "voice-dict" -> {
                CardGroup(contentPadding = PaddingValues(14.dp)) {
                    Text(ethosUiText("Names or terms often misheard"), color = colors.muted, fontSize = 13.sp)
                    Spacer(Modifier.height(10.dp))
                    SmallAction(ethosUiText("+ Add term")) { onAddVoice() }
                }
                Spacer(Modifier.height(12.dp))
                if (voice.isEmpty()) EmptyMessage(ethosUiText("Your voice dictionary is empty."))
                voice.forEachIndexed { index, item ->
                    val word = (item as? JsonPrimitive)?.contentOrNull.orEmpty()
                    CardGroup(modifier = Modifier.padding(bottom = 8.dp)) {
                        CardRow(word, trailingText = "×", onClick = { onRemoveVoice(index) })
                    }
                }
            }
            "knowledge" -> {
                var knowledgeQuery by remember { mutableStateOf("") }
                var knowledgeSearched by remember { mutableStateOf(false) }
                val items = knowledge?.arr("items").orEmpty()
                val enabledCount = items.count {
                    (((it as? JsonObject)?.get("enabled")) as? JsonPrimitive)?.booleanOrNull ?: true
                }
                val knowledgeOn = knowledge?.bool("enabled") != false
                CardGroup(contentPadding = PaddingValues(15.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(ethosUiText("Use knowledge"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.height(3.dp))
                            Text(
                                ethosUiText("Apply relevant knowledge in your tasks. When this is off, Ethos will not read or use any knowledge."),
                                color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp,
                            )
                        }
                        Spacer(Modifier.width(10.dp))
                        Switch(checked = knowledgeOn, onCheckedChange = onToggleKnowledge)
                    }
                }
                Spacer(Modifier.height(14.dp))
                Row(
                    modifier = Modifier.fillMaxWidth().padding(start = 4.dp, end = 2.dp, bottom = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        if (items.isEmpty()) ethosUiText("Knowledge entries")
                        else "${items.size} ${ethosUiText(if (items.size == 1) "entry" else "entries")} · $enabledCount ${ethosUiText("enabled")}",
                        color = colors.muted, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f),
                    )
                    Text(
                        "+ ${ethosUiText("Add knowledge")}",
                        color = colors.blue, fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable { onAddKnowledge() }.padding(horizontal = 8.dp, vertical = 5.dp),
                    )
                }
                if (items.isEmpty()) {
                    CardGroup(contentPadding = PaddingValues(22.dp)) {
                        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                            Text("🧠", fontSize = 32.sp)
                            Spacer(Modifier.height(8.dp))
                            Text(ethosUiText("No knowledge yet"), color = colors.text, fontSize = 15.5.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.height(5.dp))
                            Text(
                                ethosUiText("Add facts, preferences or instructions so Ethos can use them in every task."),
                                color = colors.muted, fontSize = 13.sp, lineHeight = 19.sp,
                                textAlign = TextAlign.Center,
                            )
                        }
                    }
                }
                items.forEachIndexed { index, el ->
                    val item = el as? JsonObject ?: return@forEachIndexed
                    val itemEnabled = ((item["enabled"] as? JsonPrimitive)?.booleanOrNull) ?: true
                    CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(15.dp)) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                            Column(Modifier.weight(1f)) {
                                Text(
                                    item.str("title").ifBlank { "Note" },
                                    color = if (itemEnabled) colors.text else colors.muted,
                                    fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis,
                                )
                                Spacer(Modifier.height(6.dp))
                                Text(
                                    item.str("content"),
                                    color = colors.muted, fontSize = 13.sp, lineHeight = 19.sp,
                                    maxLines = 5, overflow = TextOverflow.Ellipsis,
                                )
                            }
                            Spacer(Modifier.width(8.dp))
                            Switch(checked = itemEnabled, onCheckedChange = { onToggleKnowledgeItem(index, it) })
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                            horizontalArrangement = Arrangement.End,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            SmallActionInline("Edit") { onEditKnowledge(index) }
                            SmallActionInline("Delete", tint = colors.danger) { onDeleteKnowledge(index) }
                        }
                    }
                }
                Spacer(Modifier.height(10.dp))
                SectionTitle(ethosUiText("Search knowledge"))
                EthosTextField(knowledgeQuery, { knowledgeQuery = it; if (it.isBlank()) knowledgeSearched = false }, "Search saved knowledge")
                Spacer(Modifier.height(8.dp))
                SmallAction(ethosUiText("Search")) {
                    knowledgeSearched = knowledgeQuery.isNotBlank()
                    onSearchKnowledge(knowledgeQuery)
                }
                if (knowledgeSearched && state.knowledgeSearchResults.isEmpty()) {
                    EmptyMessage(ethosUiText("No matching knowledge found"))
                }
                state.knowledgeSearchResults.forEach { result ->
                    CardGroup(modifier = Modifier.padding(top = 8.dp), contentPadding = PaddingValues(13.dp)) {
                        Text(result.str("title").ifBlank { "Note" }, color = colors.text, fontWeight = FontWeight.SemiBold, fontSize = 14.5.sp)
                        if (result.str("snippet").isNotBlank()) {
                            Spacer(Modifier.height(4.dp))
                            Text(result.str("snippet"), color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp, maxLines = 4, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
            }
            "mail-ethos" -> MailSubpage(mail, state.profileState?.obj("email_agent"), onOpenMailTask, onAddWorkflow, onRemoveWorkflow, onAddSender, onRemoveSender)
            "skills" -> {
                val personal = state.skills.filter { it.str("category") == "Personal" }
                val official = state.skills.filter { it.str("category") != "Personal" }
                Text(ethosUiText("Ready-to-use skills for workflows"), color = colors.muted, fontSize = 13.sp,
                    modifier = Modifier.padding(vertical = 8.dp))
                state.skills.forEach { skill ->
                    val skillName = skill.str("name")
                    CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(skillName, color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                Spacer(Modifier.height(4.dp))
                                Text(skill.str("description"), color = colors.muted, fontSize = 12.5.sp)
                            }
                            Switch(checked = skill.bool("enabled"), onCheckedChange = { onToggleSkill(skillName, it) })
                        }
                        if (skill.str("category") == "Personal") {
                            Spacer(Modifier.height(6.dp))
                            SmallAction(ethosUiText("Delete")) { onDeleteSkill(skillName) }
                        }
                    }
                }
                if (personal.isEmpty() && official.isEmpty()) EmptyMessage(ethosUiText("No skills available"))
                SmallAction(ethosUiText("+ Create Skill"), onCreateSkill)
            }
            "connectors" -> {
                state.connectors.forEach { connector ->
                    val id = connector.str("id")
                    CardGroup(modifier = Modifier.padding(bottom = 8.dp)) {
                        Row(modifier = Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(connector.str("name"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                Text(connector.str("badge"), color = colors.muted, fontSize = 12.sp)
                            }
                            Switch(checked = connector.bool("enabled"), onCheckedChange = { onToggleConnector(id, it) })
                        }
                    }
                }
                if (state.connectors.isEmpty()) EmptyMessage(ethosUiText("No connectors configured"))
                SmallAction(ethosUiText("+ Add connector")) { onAddConnector() }
            }
            "data-controls" -> DataControlsSubpage(state.dataControls, onRunDataControl)
            "cloud-browser" -> {
                val cb = state.browserData
                CardGroup {
                    ToggleRow("Persist login", cb?.bool("persist_login") == true, onSetCloudPersist)
                }
                Spacer(Modifier.height(12.dp))
                Text(ethosUiText("Saved browser cookies") + ": ${cb?.arr("cookies")?.size ?: 0}", color = colors.muted, fontSize = 13.sp)
                Spacer(Modifier.height(10.dp))
                PillDarkButton("Clear all cookies", onClick = onClearBrowserCookies)
            }
            "wallet" -> {
                val wallet = state.walletData?.obj("wallet")
                val telemetry = state.walletData?.obj("telemetry")
                val limitValue = wallet?.get("budget_limit_usd")?.jsonString() ?: "0.00"
                val budgetNum = limitValue.toDoubleOrNull() ?: 0.0
                val exceeded = wallet?.bool("budget_exceeded") == true
                val remainingRaw = wallet?.str("budget_remaining_usd").orEmpty()
                val remainingText = when {
                    exceeded -> ethosUiText("Exceeded (chat requests blocked)")
                    remainingRaw.isBlank() -> ethosUiText("No limit set")
                    else -> "\$${remainingRaw}"
                }
                CardGroup {
                    CardRow("Payment & Budget", icon = Icons.Default.Favorite,
                        trailingText = "BYOK / Self-Hosted")
                    RowDivider()
                    CardRow("Budget limit", trailingText = "\$${limitValue}",
                        showChevron = true, onClick = onBudget)
                    RowDivider()
                    CardRow("Remaining", trailingText = remainingText)
                }
                Spacer(Modifier.height(8.dp))
                Text(
                    ethosUiText(
                        if (budgetNum > 0) "Budget enforcement: chats are blocked once estimated cost reaches the limit."
                        else "Budget enforcement: set a limit above 0 to block chats after the limit is reached."
                    ),
                    color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp,
                )
                Spacer(Modifier.height(14.dp))
                Text(ethosUiText("Live Telemetry Usage"), color = colors.muted, fontSize = 13.sp)
                CardGroup {
                    CardRow("Estimated Cost", trailingText = "\$${telemetry?.get("estimated_cost_usd")?.jsonString() ?: "0.0000"}")
                    RowDivider()
                    CardRow("Total Tokens", trailingText = telemetry?.get("total_tokens")?.jsonString() ?: "0")
                    RowDivider()
                    CardRow("LLM API Calls", trailingText = telemetry?.get("llm_calls")?.jsonString() ?: "0")
                }
            }
            "scheduled" -> {
                val jobs = state.cronJobs
                if (jobs.isEmpty()) {
                    CardGroup(contentPadding = PaddingValues(22.dp)) {
                        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                            Text("⏱", fontSize = 34.sp)
                            Spacer(Modifier.height(8.dp))
                            Text(ethosUiText("No scheduled tasks yet"), color = colors.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.height(5.dp))
                            Text(
                                ethosUiText("Create a task to let Ethos work for you automatically."),
                                color = colors.muted, fontSize = 13.sp, lineHeight = 19.sp, textAlign = TextAlign.Center,
                            )
                            Spacer(Modifier.height(14.dp))
                            PillDarkButton("+ New scheduled task", onClick = onCreateScheduledTask, modifier = Modifier.fillMaxWidth())
                        }
                    }
                } else {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(start = 4.dp, end = 2.dp, bottom = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "${jobs.size} ${ethosUiText(if (jobs.size == 1) "task" else "tasks")}",
                            color = colors.muted, fontSize = 12.5.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f),
                        )
                    }
                    jobs.forEach { job ->
                        val enabled = job.bool("enabled")
                        val status = job.str("last_status").ifBlank { "pending" }
                        val statusTone = when {
                            !enabled -> colors.muted
                            status.startsWith("error") -> colors.danger
                            status == "success" -> colors.green
                            status == "running" -> colors.blue
                            else -> colors.muted
                        }
                        val statusText = when {
                            status == "success" -> ethosUiText("Success")
                            status == "running" -> ethosUiText("Running")
                            status.startsWith("error") -> ethosUiText("Error") + status.removePrefix("error").trim().let { if (it.isNotBlank()) ": ${it.take(90)}" else "" }
                            else -> ethosUiText("Pending")
                        }
                        CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(15.dp)) {
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                                Column(Modifier.weight(1f)) {
                                    Text(
                                        job.str("name").ifBlank { "Scheduled task" },
                                        color = colors.text, fontSize = 15.5.sp, fontWeight = FontWeight.SemiBold,
                                        maxLines = 2, overflow = TextOverflow.Ellipsis,
                                    )
                                    Spacer(Modifier.height(3.dp))
                                    Text(scheduleSummary(job, enabled), color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp)
                                }
                                Spacer(Modifier.width(8.dp))
                                Box(
                                    modifier = Modifier.clip(RoundedCornerShape(999.dp))
                                        .background(if (enabled) colors.green.copy(alpha = 0.14f) else colors.muted.copy(alpha = 0.16f))
                                        .padding(horizontal = 9.dp, vertical = 4.dp),
                                ) {
                                    Text(
                                        ethosUiText(if (enabled) "Enabled" else "Paused"),
                                        color = if (enabled) colors.green else colors.muted,
                                        fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold,
                                    )
                                }
                            }
                            Spacer(Modifier.height(9.dp))
                            Text(job.str("prompt"), color = colors.text, fontSize = 13.5.sp, lineHeight = 19.sp, maxLines = 4, overflow = TextOverflow.Ellipsis)
                            Spacer(Modifier.height(10.dp))
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Box(Modifier.size(8.dp).clip(CircleShape).background(statusTone))
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    ethosUiText("Last run") + ": " + statusText,
                                    color = statusTone, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f),
                                )
                            }
                            if (job.str("last_result_preview").isNotBlank()) {
                                Spacer(Modifier.height(7.dp))
                                Text(
                                    job.str("last_result_preview"),
                                    color = colors.muted, fontSize = 12.sp, lineHeight = 17.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(9.dp)).background(colors.inputBg)
                                        .padding(horizontal = 10.dp, vertical = 7.dp),
                                )
                            }
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(top = 9.dp),
                                horizontalArrangement = Arrangement.spacedBy(2.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                if (job.str("last_session_id").isNotBlank()) {
                                    SmallActionInline("View result") { onOpenScheduledResult(job.str("last_session_id"), job.str("name")) }
                                }
                                SmallActionInline("Run now") { onRunScheduledTask(job) }
                                SmallActionInline(if (enabled) "Pause" else "Enable") { onToggleScheduledTask(job) }
                                SmallActionInline("Edit") { onEditScheduledTask(job) }
                                SmallActionInline("Delete", tint = colors.danger) { onDeleteScheduledTask(job) }
                            }
                        }
                    }
                    PillDarkButton("+ New scheduled task", onClick = onCreateScheduledTask, modifier = Modifier.fillMaxWidth())
                }
            }
            "projects" -> {
                if (state.projects.isEmpty()) EmptyMessage(ethosUiText("No projects yet"))
                state.projects.forEach { project ->
                    val id = project.str("id")
                    val name = project.str("name")
                    val active = id == state.projectActiveId
                    val tasks = ProjectWorkspaceModel.tasksForProject(id, name, state.projectTasksList, state.sessionProjects)
                    val memory = state.projectMemory[id].orEmpty()
                    CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(14.dp)) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(name, color = colors.text, fontWeight = FontWeight.SemiBold)
                                    if (active) {
                                        Spacer(Modifier.width(6.dp))
                                        Text(ethosUiText("(Active)"), color = colors.green, fontSize = 11.sp)
                                    }
                                }
                                Text(
                                    project.str("instructions").ifBlank { ethosUiText("No custom instructions set.") },
                                    color = colors.muted, fontSize = 12.sp, maxLines = 3,
                                )
                            }
                            Text(ethosUiText("Delete"), color = colors.danger, fontSize = 12.sp, modifier = Modifier.clickable { onDeleteProject(id) }.padding(8.dp))
                        }
                        Spacer(Modifier.height(8.dp))
                        Text(ethosUiText("Tasks") + " (${tasks.size})", color = colors.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        if (tasks.isEmpty()) {
                            Text(ethosUiText("No tasks in this project yet.") , color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(vertical = 4.dp))
                        }
                        tasks.forEach { task ->
                            Text(
                                task.title,
                                color = colors.blue,
                                fontSize = 13.sp,
                                modifier = Modifier.fillMaxWidth().clickable {
                                    onOpenTask(TaskSummary(sessionId = task.sessionId, title = task.title, projectName = task.projectName))
                                }.padding(vertical = 6.dp),
                            )
                        }
                        Spacer(Modifier.height(6.dp))
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Text(ethosUiText("Project memory") + " (${memory.size})", color = colors.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                            if (memory.isNotEmpty()) {
                                Text(ethosUiText("Clear memory"), color = colors.danger, fontSize = 12.sp, modifier = Modifier.clickable { onClearProjectMemory(id) }.padding(6.dp))
                            }
                            Text(ethosUiText("Add memory"), color = colors.blue, fontSize = 12.sp, modifier = Modifier.clickable { onAddProjectMemory(project) }.padding(6.dp))
                        }
                        if (memory.isEmpty()) {
                            Text(ethosUiText("No project memory yet."), color = colors.muted, fontSize = 12.sp, modifier = Modifier.padding(vertical = 4.dp))
                        }
                        memory.forEach { item ->
                            Text("• $item", color = colors.text, fontSize = 12.sp, modifier = Modifier.padding(vertical = 2.dp))
                        }
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (active) {
                                SmallActionInline(ethosUiText("Remove from Current Task")) { onAssignProject("") }
                            } else {
                                SmallActionInline(ethosUiText("Use in Current Task")) { onAssignProject(id) }
                            }
                            SmallActionInline(ethosUiText("Edit")) { onUpdateProject(project) }
                        }
                    }
                }
                SmallAction(ethosUiText("+ Create project"), onCreateProject)
            }
            "integrations" -> {
                val integrations = profile?.obj("integrations")
                val slack = integrations?.obj("slack")
                val cue = integrations?.obj("cue_apps")
                CardGroup {
                    CardRow("Slack", icon = Icons.Default.Send, trailingText = if (slack?.bool("connected") == true) "Connected" else "Not configured",
                        showChevron = true, onClick = { onComingSoon("Slack settings are coming in the next parity pass.") })
                    RowDivider()
                    CardRow("Telegram / Webhook", icon = Icons.Default.Share,
                        trailingText = if (cue?.str("webhook").isNullOrBlank()) "Not configured" else "Configured",
                        showChevron = true, onClick = { onComingSoon("Webhook settings are coming in the next parity pass.") })
                }
                Spacer(Modifier.height(12.dp))
                EmptyMessage(ethosUiText("External messaging connections require service credentials."))
            }
            "eval" -> JsonDataCard(state.evalData)
            "email-agent" -> {
                val email = profile?.obj("email_agent")
                CardGroup {
                    CardRow("Email service", trailingText = if (email?.bool("configured") == true) "Configured" else "Not configured")
                    RowDivider()
                    CardRow("Address", trailingText = email?.str("address").orEmpty().ifBlank { "Not set" })
                }
                Spacer(Modifier.height(10.dp))
                EmptyMessage(ethosUiText("SMTP/IMAP credentials are configured on the server. The native setup form is part of the next channel pass."))
            }
            "phone-agent" -> {
                val phone = profile?.obj("phone_agent")
                CardGroup {
                    CardRow("Device", trailingText = phone?.str("name").orEmpty().ifBlank { "Ethos Mobile-01" })
                    RowDivider()
                    CardRow("Status", trailingText = phone?.str("status").orEmpty().ifBlank { "stopped" })
                }
                EmptyMessage(ethosUiText("Phone control uses the configured server bridge."))
            }
            "my-computer" -> {
                val computer = profile?.obj("my_computer")
                val cc = state.cloudComputers
                val runtimeLabel = when {
                    cc.e2bConfigured -> "E2B configured"
                    cc.dockerAvailable -> "Docker available"
                    else -> "No sandbox runtime (install Docker or set E2B_API_KEY)"
                }
                CardGroup {
                    CardRow("Local devices", trailingText = "${computer?.arr("local_devices")?.size ?: 0}")
                    RowDivider()
                    CardRow("Cloud runtime", trailingText = runtimeLabel)
                    RowDivider()
                    CardRow("Cloud computers", trailingText = "${cc.sandboxes.size}")
                }
                Spacer(Modifier.height(12.dp))
                cc.sandboxes.forEach { sandbox ->
                    CardGroup(modifier = Modifier.padding(bottom = 8.dp)) {
                        Row(modifier = Modifier.fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    sandbox.sandboxId.ifBlank { sandbox.containerName }.ifBlank { sandbox.mode.ifBlank { "sandbox" } },
                                    color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                                )
                                Text(
                                    listOf(sandbox.mode, sandbox.image, sandbox.status).filter { it.isNotBlank() }.joinToString(" · "),
                                    color = colors.muted, fontSize = 12.sp,
                                )
                            }
                            SmallActionInline(ethosUiText("Remove"), tint = colors.danger) { onDestroyCloudComputer() }
                        }
                    }
                }
                if (cc.sandboxes.isEmpty()) EmptyMessage(ethosUiText("No cloud computers provisioned"))
                Spacer(Modifier.height(10.dp))
                PillDarkButton("+ Create a Cloud Computer", onClick = onProvisionCloudComputer, modifier = Modifier.fillMaxWidth())
            }
            "clear-cache" -> {
                Text(ethosUiText("Cached data helps speed things up. Clearing it may cause content to reload."), color = colors.muted,
                    fontSize = 14.sp, modifier = Modifier.padding(vertical = 12.dp))
                PillDarkButton("Clear cache", onClick = onClearCache)
            }
            "help" -> {
                CardGroup(contentPadding = PaddingValues(16.dp)) {
                    Text(ethosUiText("Ethos Agent Help"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.height(8.dp))
                    Text(ethosUiText("The Android client connects to your local or remote Ethos server. Use the server address configured during setup."),
                        color = colors.muted, fontSize = 14.sp)
                }
            }
            else -> EmptyMessage(ethosUiText("This section is not available yet."))
        }
    }
}

@Composable
private fun MailSubpage(
    mail: JsonObject?,
    emailAgent: JsonObject?,
    onOpenTask: () -> Unit,
    onAddWorkflow: () -> Unit,
    onRemoveWorkflow: (Int) -> Unit,
    onAddSender: () -> Unit,
    onRemoveSender: (Int) -> Unit,
) {
    val colors = LocalEthosColors.current
    var tab by remember { mutableStateOf(0) }
    val gatewayReady = emailAgent?.bool("configured") == true
    CardGroup(contentPadding = PaddingValues(14.dp)) {
        Text(ethosUiText("Mail Ethos"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(5.dp))
        Text(
            ethosUiText("Mail Ethos connects to your Email gateway (SMTP/IMAP). Running an email task here executes a local agent task on this server."),
            color = colors.muted, fontSize = 13.sp,
        )
    }
    Spacer(Modifier.height(12.dp))
    SegTabs(listOf("Settings", "Inbox"), tab, { tab = it })
    Spacer(Modifier.height(12.dp))
    if (tab == 0) {
        SectionTitle(ethosUiText("Ethos's email"))
        CardGroup {
            CardRow("Email gateway", icon = Icons.Default.Email,
                trailingText = if (gatewayReady) emailAgent?.str("address").orEmpty().ifBlank { "Configured" } else "Not configured")
            RowDivider()
            CardRow("Ethos's email", trailingText = mail?.str("address").orEmpty().ifBlank { "Not configured" })
        }
        if (!gatewayReady) {
            Spacer(Modifier.height(6.dp))
            Text(
                ethosUiText("Real sending and receiving requires SMTP/IMAP configuration in Email settings; tasks still run locally without it."),
                color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp,
            )
        }
        Spacer(Modifier.height(12.dp))
        SectionTitle(ethosUiText("Workflow email"))
        if (mail?.arr("workflows").isNullOrEmpty()) EmptyMessage(ethosUiText("No workflow aliases"))
        mail?.arr("workflows").orEmpty().forEachIndexed { index, item ->
            val workflow = item as? JsonObject ?: return@forEachIndexed
            CardGroup(modifier = Modifier.padding(bottom = 8.dp)) {
                CardRow("${workflow.str("alias")}\n${workflow.str("instruction")}", trailingText = "×", onClick = { onRemoveWorkflow(index) })
            }
        }
        SmallAction(ethosUiText("Add workflow email"), onAddWorkflow)
        Spacer(Modifier.height(12.dp))
        SectionTitle(ethosUiText("Approved senders"))
        mail?.arr("approved_senders").orEmpty().forEachIndexed { index, item ->
            CardGroup(modifier = Modifier.padding(bottom = 8.dp)) {
                CardRow((item as? JsonPrimitive)?.contentOrNull.orEmpty(), trailingText = "×", onClick = { onRemoveSender(index) })
            }
        }
        SmallAction(ethosUiText("Add allowed sender"), onAddSender)
    } else {
        val inbox = mail?.arr("inbox").orEmpty()
        if (inbox.isEmpty()) {
            EmptyMessage(ethosUiText("No emails received yet"))
            SmallAction(ethosUiText("+ Send Test Email Task"), onOpenTask)
        }
        inbox.forEach { item ->
            val entry = item as? JsonObject ?: return@forEach
            CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(14.dp)) {
                Text("${entry.str("sender")} · ${entry.str("status")}", color = colors.muted, fontSize = 12.sp)
                Spacer(Modifier.height(5.dp))
                Text(entry.str("subject"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(5.dp))
                Text(entry.str("body"), color = colors.muted, fontSize = 13.sp)
                if (entry.str("result").isNotBlank()) {
                    Spacer(Modifier.height(8.dp))
                    Text(entry.str("result"), color = colors.text, fontSize = 13.sp)
                }
            }
        }
    }
}

@Composable
private fun DataControlsSubpage(data: JsonObject?, onAction: (String, String, String) -> Unit) {
    val categories = listOf(
        "shared_tasks" to "Shared tasks",
        "archived_tasks" to "Archived tasks",
        "shared_files" to "Shared files",
        "deployed_websites" to "Deployed websites",
        "apps" to "Apps",
    )
    categories.forEach { (key, label) ->
        val array = data?.arr(key).orEmpty()
        CardGroup(modifier = Modifier.padding(bottom = 12.dp), contentPadding = PaddingValues(14.dp)) {
            Text(ethosUiText(label), color = LocalEthosColors.current.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(8.dp))
            if (array.isEmpty()) Text(ethosUiText("No items"), color = LocalEthosColors.current.muted, fontSize = 13.sp)
            array.take(12).forEach { element ->
                val item = element as? JsonObject ?: return@forEach
                val id = item.str("session_id").ifBlank { item.str("id") }
                val file = item.str("name")
                val title = item.str("title").ifBlank { file.ifBlank { id } }
                Row(modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(ethosUiText(title), color = LocalEthosColors.current.text, fontSize = 13.sp, modifier = Modifier.weight(1f), maxLines = 2)
                    if (key == "archived_tasks") SmallActionInline("Restore") { onAction("unarchive", id, "") }
                    if (key == "shared_tasks") SmallActionInline("Unshare") { onAction("unshare", id, "") }
                    if (key in listOf("shared_files", "deployed_websites", "apps")) SmallActionInline("Delete") { onAction("delete_file", "", file) }
                }
            }
        }
    }
}

@Composable
private fun JsonDataCard(data: JsonObject?) {
    val colors = LocalEthosColors.current
    if (data == null) {
        EmptyMessage(ethosUiText("No evaluation data available"))
        return
    }
    CardGroup(contentPadding = PaddingValues(14.dp)) {
        JsonSummary(data, colors)
    }
}

@Composable
private fun JsonSummary(data: JsonObject, colors: ai.ethos.agent.ui.theme.EthosColors, depth: Int = 0) {
    data.entries.take(30).forEach { (key, value) ->
        when (value) {
            is JsonObject -> {
                Text(key.replace('_', ' '), color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(top = 8.dp, bottom = 4.dp))
                JsonSummary(value, colors, depth + 1)
            }
            is JsonArray -> Text(ethosUiText("$key: ${value.size} items"), color = colors.muted, fontSize = 13.sp,
                modifier = Modifier.padding(vertical = 4.dp))
            else -> Text(ethosUiText("$key: ${value.jsonString()}"), color = colors.muted, fontSize = 13.sp,
                modifier = Modifier.padding(vertical = 4.dp))
        }
    }
}

@Composable
private fun MenuRows(items: List<ProfileMenuItem>, onOpenSubpage: (String) -> Unit) {
    items.forEachIndexed { index, item ->
        CardRow(
            title = item.title,
            icon = item.icon,
            trailingText = item.trailing,
            showChevron = item.subpage != null,
            onClick = item.action ?: item.subpage?.let { { onOpenSubpage(it) } },
        )
        if (index != items.lastIndex) RowDivider()
    }
}

@Composable
private fun SelectableRow(title: String, subtitle: String, selected: Boolean, onClick: () -> Unit) {
    val colors = LocalEthosColors.current
    Row(
        modifier = Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(ethosUiText(title), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
            if (subtitle.isNotBlank()) Text(ethosUiText(subtitle), color = colors.muted, fontSize = 12.5.sp)
        }
        if (selected) Icon(Icons.Default.Check, contentDescription = "Selected", tint = colors.blue, modifier = Modifier.size(19.dp))
    }
}

@Composable
private fun ToggleRow(title: String, checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    val colors = LocalEthosColors.current
    Row(modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
        Text(ethosUiText(title), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
        Switch(checked = checked, onCheckedChange = onCheckedChange)
    }
}

@Composable
private fun ConfirmDialog(
    title: String,
    message: String,
    confirmLabel: String,
    destructive: Boolean = false,
    onDismiss: () -> Unit,
    onConfirm: () -> Unit,
) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = onDismiss) {
        Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface).padding(20.dp)) {
            Text(ethosUiText(title), color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(10.dp))
            Text(ethosUiText(message), color = colors.muted, fontSize = 14.sp, lineHeight = 21.sp)
            Spacer(Modifier.height(18.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton(confirmLabel, onClick = onConfirm, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ProfileModelDialog(selected: String, onClose: () -> Unit, onSelect: (String) -> Unit) {
    val colors = LocalEthosColors.current
    Dialog(onDismissRequest = onClose) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface).padding(18.dp)) {
            Text(ethosUiText("Choose a model"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
            listOf("max" to "Ethos Max", "standard" to "Ethos Standard", "lite" to "Ethos Lite").forEach { (key, label) ->
                Row(
                    Modifier.fillMaxWidth().clickable { onSelect(key) }.padding(horizontal = 4.dp, vertical = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(ethosUiText(label), color = colors.text, fontSize = 14.sp)
                    if (selected == label) Text(ethosUiText("✓"), color = colors.blue, fontWeight = FontWeight.Bold)
                }
                RowDivider()
            }
            PillLightButton("Close", onClose, Modifier.padding(top = 10.dp))
        }
    }
}

@Composable
private fun TextEntryDialog(
    title: String,
    initial: String,
    placeholder: String,
    keyboard: KeyboardType = KeyboardType.Text,
    visualTransformation: androidx.compose.ui.text.input.VisualTransformation = androidx.compose.ui.text.input.VisualTransformation.None,
    onDismiss: () -> Unit,
    onSave: (String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var value by remember(title) { mutableStateOf(initial) }
    Dialog(onDismissRequest = onDismiss) {
        Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface).padding(20.dp)) {
            Text(ethosUiText(title), color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(14.dp))
            EthosTextField(value, { value = it }, placeholder, keyboardOptions = KeyboardOptions(keyboardType = keyboard), visualTransformation = visualTransformation)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton("Save", onClick = { onSave(value) }, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun TwoFieldDialog(
    title: String,
    firstPlaceholder: String,
    secondPlaceholder: String,
    initialFirst: String = "",
    initialSecond: String = "",
    onDismiss: () -> Unit,
    onSave: (String, String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var first by remember(title) { mutableStateOf(initialFirst) }
    var second by remember(title) { mutableStateOf(initialSecond) }
    Dialog(onDismissRequest = onDismiss) {
        Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface).padding(20.dp)) {
            Text(ethosUiText(title), color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(14.dp))
            EthosTextField(first, { first = it }, firstPlaceholder)
            Spacer(Modifier.height(10.dp))
            EthosTextField(second, { second = it }, secondPlaceholder, singleLine = false, minHeight = 96.dp)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton("Save", onClick = { onSave(first, second) }, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ConnectorDialog(
    onDismiss: () -> Unit,
    onSave: (String, String, String, String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var provider by remember { mutableStateOf("zapier") }
    var name by remember { mutableStateOf("") }
    var endpointUrl by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    Dialog(onDismissRequest = onDismiss) {
        Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface).padding(20.dp)) {
            Text(ethosUiText("Add Connector"), color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(14.dp))
            EthosTextField(provider, { provider = it }, "Provider (e.g. zapier, github, slack)")
            Spacer(Modifier.height(10.dp))
            EthosTextField(name, { name = it }, "Connection name")
            Spacer(Modifier.height(10.dp))
            EthosTextField(endpointUrl, { endpointUrl = it }, "Endpoint / webhook URL (optional)", keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            Spacer(Modifier.height(10.dp))
            EthosTextField(apiKey, { apiKey = it }, "API key / token (optional)", visualTransformation = PasswordVisualTransformation())
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton("Save", onClick = { onSave(provider, name, endpointUrl, apiKey) }, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ScheduledTaskDialog(
    initial: JsonObject? = null,
    onDismiss: () -> Unit,
    onSave: (String, String, String, String, Int, Boolean, Boolean) -> Unit,
) {
    val colors = LocalEthosColors.current
    val key = initial?.str("job_id").orEmpty()
    var name by remember(key) { mutableStateOf(initial?.str("name").orEmpty()) }
    var prompt by remember(key) { mutableStateOf(initial?.str("prompt").orEmpty()) }
    var recurrence by remember(key) { mutableStateOf(initial?.str("recurrence").orEmpty().ifBlank { "daily" }) }
    var time by remember(key) { mutableStateOf(initial?.str("time").orEmpty().ifBlank { "08:00" }) }
    var weekday by remember(key) { mutableStateOf(initial?.int("weekday")?.takeIf { it in 0..6 } ?: 0) }
    var neverEnds by remember(key) { mutableStateOf(initial?.bool("never_ends") ?: true) }
    var skipConfirmations by remember(key) { mutableStateOf(initial?.bool("skip_confirmations") ?: false) }
    var errorKey by remember(key) { mutableStateOf<String?>(null) }
    val frequencies = listOf("daily" to "Daily", "weekly" to "Weekly", "hourly" to "Hourly")
    val weekdayNames = listOf("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    Dialog(onDismissRequest = onDismiss) {
        Column(
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface)
                .verticalScroll(rememberScrollState()).padding(20.dp),
        ) {
            Text(
                ethosUiText(if (initial == null) "New scheduled task" else "Edit scheduled task"),
                color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                ethosUiText("Ethos runs the prompt automatically. Each result opens as a conversation."),
                color = colors.muted, fontSize = 12.5.sp, lineHeight = 18.sp,
            )
            Spacer(Modifier.height(14.dp))
            EthosTextField(name, { name = it }, "Task name")
            Spacer(Modifier.height(10.dp))
            EthosTextField(prompt, { prompt = it; errorKey = null }, "What should Ethos do?", singleLine = false, minHeight = 90.dp)
            Spacer(Modifier.height(12.dp))
            Text(ethosUiText("Repeat"), color = colors.muted, fontSize = 13.sp)
            Spacer(Modifier.height(7.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                frequencies.forEach { (value, label) ->
                    val selected = recurrence == value
                    Box(
                        modifier = Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                            .background(if (selected) colors.darkButton else colors.inputBg)
                            .clickable { recurrence = value; errorKey = null }.padding(vertical = 10.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            ethosUiText(label),
                            color = if (selected) colors.darkButtonText else colors.text,
                            fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
            }
            if (recurrence == "weekly") {
                Spacer(Modifier.height(10.dp))
                Text(ethosUiText("Day"), color = colors.muted, fontSize = 13.sp)
                Spacer(Modifier.height(7.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    weekdayNames.forEachIndexed { index, dayName ->
                        val selected = weekday == index
                        Box(
                            modifier = Modifier.weight(1f).clip(RoundedCornerShape(10.dp))
                                .background(if (selected) colors.darkButton else colors.inputBg)
                                .clickable { weekday = index }.padding(vertical = 9.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                ethosUiText(dayName.take(3)),
                                color = if (selected) colors.darkButtonText else colors.text,
                                fontSize = 10.5.sp, fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            EthosTextField(time, { time = it; errorKey = null }, "Time (HH:MM)")
            Spacer(Modifier.height(8.dp))
            Row(
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { neverEnds = !neverEnds }.padding(vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(ethosUiText("Never ends"), color = colors.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                    Text(ethosUiText("Pause automatically after the first successful run when off."), color = colors.muted, fontSize = 12.sp, lineHeight = 17.sp)
                }
                Spacer(Modifier.width(8.dp))
                Switch(checked = neverEnds, onCheckedChange = { neverEnds = it })
            }
            Row(
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { skipConfirmations = !skipConfirmations }.padding(vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(ethosUiText("Skip confirmations"), color = colors.text, fontSize = 14.5.sp, fontWeight = FontWeight.Medium)
                    Text(ethosUiText("Allow external actions without asking first."), color = colors.muted, fontSize = 12.sp, lineHeight = 17.sp)
                }
                Spacer(Modifier.width(8.dp))
                Switch(checked = skipConfirmations, onCheckedChange = { skipConfirmations = it })
            }
            errorKey?.let { keyName ->
                Spacer(Modifier.height(8.dp))
                Text(ethosUiText(keyName), color = colors.danger, fontSize = 12.5.sp)
            }
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton(
                    if (initial == null) "Create" else "Save",
                    onClick = {
                        val cleanPrompt = prompt.trim()
                        val cleanTime = time.trim()
                        when {
                            cleanPrompt.isBlank() -> errorKey = "Please enter a prompt"
                            recurrence != "interval" && !Regex("^([01]\\d|2[0-3]):[0-5]\\d$").matches(cleanTime) ->
                                errorKey = "Invalid time (use HH:MM)"
                            else -> onSave(
                                name.trim().ifBlank { "Scheduled task" },
                                cleanPrompt,
                                recurrence,
                                cleanTime,
                                if (recurrence == "weekly") weekday else -1,
                                neverEnds,
                                skipConfirmations,
                            )
                        }
                    },
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

@Composable
private fun SmallAction(text: String, onClick: () -> Unit) {
    val colors = LocalEthosColors.current
    Box(
        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(colors.inputBg)
            .clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 11.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(ethosUiText(text), color = colors.text, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun SmallActionInline(text: String, tint: Color? = null, onClick: () -> Unit) {
    val colors = LocalEthosColors.current
    Text(ethosUiText(text), color = tint ?: colors.blue, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
        modifier = Modifier.clickable(onClick = onClick).padding(horizontal = 6.dp, vertical = 8.dp))
}

private fun formatNextRun(raw: String): String {
    if (raw.isBlank()) return ""
    return runCatching {
        java.time.OffsetDateTime.parse(raw)
            .atZoneSameInstant(java.time.ZoneId.systemDefault())
            .format(java.time.format.DateTimeFormatter.ofPattern("MMM d, HH:mm"))
    }.getOrElse { raw.replace('T', ' ').take(16) }
}

@Composable
private fun scheduleSummary(job: JsonObject, enabled: Boolean): String {
    val recurrence = job.str("recurrence").ifBlank { "interval" }.lowercase()
    val time = job.str("time").ifBlank { "08:00" }
    val timezone = job.str("timezone").ifBlank { "UTC" }
    val weekday = job.int("weekday")
    val interval = job.int("interval_minutes").takeIf { it > 0 } ?: 60
    val weekdayNames = listOf("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    val schedule = when (recurrence) {
        "weekly" -> listOf(ethosUiText("Weekly"), ethosUiText(weekdayNames.getOrElse(weekday) { weekdayNames[0] }), time).joinToString(" · ")
        "hourly" -> listOf(ethosUiText("Hourly"), time).joinToString(" · ")
        "interval" -> if (interval % 60 == 0) {
            ethosUiText("Every") + " " + (interval / 60) + " " + ethosUiText(if (interval == 60) "hour" else "hours")
        } else {
            ethosUiText("Every") + " $interval " + ethosUiText("minutes")
        }
        else -> listOf(ethosUiText("Daily"), time).joinToString(" · ")
    }
    val next = if (enabled) formatNextRun(job.str("next_run_iso")) else ""
    return buildList {
        add(schedule)
        if (timezone.isNotBlank()) add(timezone)
        if (next.isNotBlank()) add(ethosUiText("Next") + ": " + next)
    }.joinToString(" · ")
}

@Composable
private fun EmptyMessage(text: String) {
    val colors = LocalEthosColors.current
    Box(modifier = Modifier.fillMaxWidth().padding(vertical = 28.dp), contentAlignment = Alignment.Center) {
        Text(ethosUiText(text), color = colors.muted, fontSize = 14.sp)
    }
}

@Composable
private fun SectionTitle(text: String) {
    Text(ethosUiText(text), color = LocalEthosColors.current.muted, fontSize = 13.sp, fontWeight = FontWeight.Medium,
        modifier = Modifier.padding(start = 4.dp, bottom = 7.dp))
}

private fun JsonElement?.jsonString(): String = (this as? JsonPrimitive)?.contentOrNull.orEmpty()

private fun subpageTitle(page: String): String = when (page) {
    "account" -> "Account"
    "language" -> "Language"
    "appearance" -> "Appearance"
    "voice-dict" -> "Voice input dictionary"
    "knowledge" -> "Knowledge"
    "mail-ethos" -> "Mail Ethos"
    "skills" -> "Skills"
    "connectors" -> "Connectors"
    "data-controls" -> "Data controls"
    "cloud-browser" -> "Cloud Browser"
    "wallet" -> "Wallet"
    "scheduled" -> "Scheduled tasks"
    "projects" -> "Projects"
    "integrations" -> "Integrations"
    "email-agent" -> "Email"
    "phone-agent" -> "Phone"
    "my-computer" -> "My computer"
    "clear-cache" -> "Clear cache"
    "eval" -> "Evaluation & Training Data"
    "help" -> "Get help"
    else -> page.replace('-', ' ').replaceFirstChar { it.uppercase() }
}
