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
    onCreateProject: (String) -> Unit,
    onDeleteProject: (String) -> Unit,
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
    onAddConnector: (String) -> Unit,
    onToggleConnector: (String, Boolean) -> Unit,
    onRunDataControl: (String, String, String) -> Unit,
    onSetBudget: (Double) -> Unit,
    onSetCloudPersist: (Boolean) -> Unit,
    onClearBrowserCookies: () -> Unit,
    onClearCache: () -> Unit,
    onCreateScheduledTask: (String, String, String, String) -> Unit,
    onUpdateScheduledTask: (JsonObject, String, String, String, String, Int) -> Unit,
    onToggleScheduledTask: (JsonObject) -> Unit,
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
                onDeleteKnowledge = onDeleteKnowledge,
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
                onTriggerMail = onTriggerMail,
                onClearCache = onClearCache,
                onSetCloudPersist = onSetCloudPersist,
                onClearBrowserCookies = onClearBrowserCookies,
                onRunDataControl = onRunDataControl,
                onCreateScheduledTask = { editingScheduledTask = null; scheduledTaskDialog = true },
                onEditScheduledTask = { editingScheduledTask = it; scheduledTaskDialog = true },
                onToggleScheduledTask = onToggleScheduledTask,
                onDeleteScheduledTask = onDeleteScheduledTask,
                onOpenScheduledResult = onOpenScheduledResult,
                onCreateProject = { projectDialog = true },
                onDeleteProject = onDeleteProject,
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
    if (projectDialog) TextEntryDialog("Create project", "", "Project name", onDismiss = { projectDialog = false }) {
        projectDialog = false
        onCreateProject(it)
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
    if (addConnector) TextEntryDialog("Add Connector", "", "Connector / MCP server name", onDismiss = { addConnector = false }) {
        addConnector = false; onAddConnector(it)
    }
    if (budgetDialog) TextEntryDialog("Monthly BYOK Budget (USD)", "", "0.00", keyboard = KeyboardType.Decimal,
        onDismiss = { budgetDialog = false }) { budget -> budgetDialog = false; onSetBudget(budget.toDoubleOrNull() ?: 0.0) }
    if (mailTaskDialog) TwoFieldDialog("Send Email Task to Ethos", "Subject", "Task instructions", onDismiss = { mailTaskDialog = false }) { subject, body ->
        mailTaskDialog = false; onTriggerMail(subject, body)
    }
    if (scheduledTaskDialog) ScheduledTaskDialog(
        initial = editingScheduledTask,
        onDismiss = { scheduledTaskDialog = false },
        onCreate = { name, prompt, recurrence, time ->
            scheduledTaskDialog = false
            val existing = editingScheduledTask
            if (existing == null) onCreateScheduledTask(name, prompt, recurrence, time)
            else onUpdateScheduledTask(existing, name, prompt, recurrence, time, existing.int("weekday"))
            editingScheduledTask = null
        },
    )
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
    onTriggerMail: (String, String) -> Unit,
    onClearCache: () -> Unit,
    onSetCloudPersist: (Boolean) -> Unit,
    onClearBrowserCookies: () -> Unit,
    onRunDataControl: (String, String, String) -> Unit,
    onCreateScheduledTask: () -> Unit,
    onEditScheduledTask: (JsonObject) -> Unit,
    onToggleScheduledTask: (JsonObject) -> Unit,
    onDeleteScheduledTask: (JsonObject) -> Unit,
    onOpenScheduledResult: (String, String) -> Unit,
    onCreateProject: () -> Unit,
    onDeleteProject: (String) -> Unit,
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
                CardGroup {
                    ToggleRow("Use knowledge", knowledge?.bool("enabled") != false, onToggleKnowledge)
                }
                Spacer(Modifier.height(8.dp))
                Text(ethosUiText("Apply relevant knowledge in your tasks."), color = colors.muted, fontSize = 13.sp,
                    modifier = Modifier.padding(horizontal = 4.dp, vertical = 8.dp))
                val items = knowledge?.arr("items").orEmpty()
                if (items.isEmpty()) EmptyMessage(ethosUiText("No knowledge yet"))
                items.forEachIndexed { index, el ->
                    val item = el as? JsonObject ?: return@forEachIndexed
                    CardGroup(modifier = Modifier.padding(bottom = 10.dp), contentPadding = PaddingValues(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween,
                            modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(item.str("title"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                                Spacer(Modifier.height(5.dp))
                                Text(item.str("content"), color = colors.muted, fontSize = 13.sp)
                            }
                            Checkbox(checked = item.bool("enabled"), onCheckedChange = { onToggleKnowledgeItem(index, it) })
                            Text(ethosUiText("Edit"), color = colors.blue, modifier = Modifier.clickable { onEditKnowledge(index) }.padding(8.dp))
                            Text(ethosUiText("×"), color = colors.danger, modifier = Modifier.clickable { onDeleteKnowledge(index) }.padding(8.dp))
                        }
                    }
                }
                Spacer(Modifier.height(12.dp))
                SectionTitle(ethosUiText("Search knowledge"))
                EthosTextField(knowledgeQuery, { knowledgeQuery = it }, "Search saved knowledge")
                Spacer(Modifier.height(8.dp))
                SmallAction(ethosUiText("Search")) { knowledgeSearched = knowledgeQuery.isNotBlank(); onSearchKnowledge(knowledgeQuery) }
                if (knowledgeSearched && state.knowledgeSearchResults.isEmpty()) EmptyMessage(ethosUiText("No matching knowledge found"))
                state.knowledgeSearchResults.forEach { result ->
                    CardGroup(modifier = Modifier.padding(top = 8.dp), contentPadding = PaddingValues(12.dp)) {
                        Text(result.str("title"), color = colors.text, fontWeight = FontWeight.SemiBold)
                        Text(result.str("snippet"), color = colors.muted, fontSize = 13.sp, modifier = Modifier.padding(top = 4.dp))
                    }
                }
                SmallAction(ethosUiText("+ Add now"), onAddKnowledge)
            }
            "mail-ethos" -> MailSubpage(mail, onOpenMailTask, onAddWorkflow, onRemoveWorkflow, onAddSender, onRemoveSender)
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
                CardGroup {
                    CardRow("Payment & Budget", icon = Icons.Default.Favorite,
                        trailingText = "BYOK / Self-Hosted", onClick = { })
                    RowDivider()
                    CardRow("Budget limit", trailingText = "\$${wallet?.get("budget_limit_usd")?.jsonString() ?: "0.00"}",
                        showChevron = true, onClick = onBudget)
                }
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
                if (state.cronJobs.isEmpty()) EmptyMessage(ethosUiText("No scheduled tasks yet"))
                state.cronJobs.forEach { job ->
                    CardGroup(modifier = Modifier.padding(bottom = 8.dp), contentPadding = PaddingValues(14.dp)) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Text(job.str("name").ifBlank { "Scheduled task" }, color = colors.text, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                            Text(ethosUiText(if (job.bool("enabled")) "Enabled" else "Paused"), color = if (job.bool("enabled")) colors.green else colors.muted, fontSize = 12.sp)
                        }
                        Text(job.str("prompt"), color = colors.muted, fontSize = 13.sp, maxLines = 4, overflow = TextOverflow.Ellipsis)
                        Spacer(Modifier.height(8.dp))
                        Text(
                            scheduleSummary(job),
                            color = colors.muted,
                            fontSize = 12.sp,
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                            if (job.str("last_session_id").isNotBlank()) {
                                SmallActionInline("View result") {
                                    onOpenScheduledResult(job.str("last_session_id"), job.str("name"))
                                }
                            }
                            SmallActionInline(if (job.bool("enabled")) "Pause" else "Enable") { onToggleScheduledTask(job) }
                            SmallActionInline("Edit") { onEditScheduledTask(job) }
                            SmallActionInline("Delete") { onDeleteScheduledTask(job) }
                        }
                    }
                }
                SmallAction(ethosUiText("+ New scheduled task"), onCreateScheduledTask)
            }
            "projects" -> {
                if (state.projects.isEmpty()) EmptyMessage(ethosUiText("No projects yet"))
                state.projects.forEach { project ->
                    val id = project.str("id")
                    CardGroup(modifier = Modifier.padding(bottom = 8.dp), contentPadding = PaddingValues(14.dp)) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(project.str("name"), color = colors.text, fontWeight = FontWeight.SemiBold)
                                if (project.str("instructions").isNotBlank()) Text(project.str("instructions"), color = colors.muted, fontSize = 12.sp, maxLines = 3)
                            }
                            Text(ethosUiText("Delete"), color = colors.danger, fontSize = 12.sp, modifier = Modifier.clickable { onDeleteProject(id) }.padding(8.dp))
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
                CardGroup {
                    CardRow("Local devices", trailingText = "${computer?.arr("local_devices")?.size ?: 0}")
                    RowDivider()
                    CardRow("Cloud computers", trailingText = "${computer?.arr("cloud_computers")?.size ?: 0}")
                }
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
    onOpenTask: () -> Unit,
    onAddWorkflow: () -> Unit,
    onRemoveWorkflow: (Int) -> Unit,
    onAddSender: () -> Unit,
    onRemoveSender: (Int) -> Unit,
) {
    val colors = LocalEthosColors.current
    var tab by remember { mutableStateOf(0) }
    CardGroup(contentPadding = PaddingValues(14.dp)) {
        Text(ethosUiText("Mail Ethos"), color = colors.text, fontSize = 17.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(5.dp))
        Text(ethosUiText("Email Ethos to create a task. CC others to collaborate."), color = colors.muted, fontSize = 13.sp)
    }
    Spacer(Modifier.height(12.dp))
    SegTabs(listOf("Settings", "Inbox"), tab, { tab = it })
    Spacer(Modifier.height(12.dp))
    if (tab == 0) {
        SectionTitle(ethosUiText("Ethos's email"))
        CardGroup { CardRow(mail?.str("address").orEmpty().ifBlank { "Not configured" }, icon = Icons.Default.Email) }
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
private fun ScheduledTaskDialog(
    initial: JsonObject? = null,
    onDismiss: () -> Unit,
    onCreate: (String, String, String, String) -> Unit,
) {
    val colors = LocalEthosColors.current
    var name by remember(initial?.str("job_id")) { mutableStateOf(initial?.str("name").orEmpty()) }
    var prompt by remember(initial?.str("job_id")) { mutableStateOf(initial?.str("prompt").orEmpty()) }
    var recurrence by remember(initial?.str("job_id")) { mutableStateOf(initial?.str("recurrence").orEmpty().ifBlank { "daily" }) }
    var time by remember(initial?.str("job_id")) { mutableStateOf(initial?.str("time").orEmpty().ifBlank { "08:00" }) }
    val frequencies = listOf("daily" to "Daily", "weekly" to "Weekly", "hourly" to "Hourly")
    Dialog(onDismissRequest = onDismiss) {
        Column(
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(colors.surface)
                .verticalScroll(rememberScrollState()).padding(20.dp),
        ) {
            Text(ethosUiText("New scheduled task"), color = colors.text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(14.dp))
            EthosTextField(name, { name = it }, "Task name")
            Spacer(Modifier.height(10.dp))
            EthosTextField(prompt, { prompt = it }, "What should Ethos do?", singleLine = false, minHeight = 90.dp)
            Spacer(Modifier.height(12.dp))
            Text(ethosUiText("Repeat"), color = colors.muted, fontSize = 13.sp)
            Spacer(Modifier.height(7.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                frequencies.forEach { (value, label) ->
                    val selected = recurrence == value
                    Box(
                        modifier = Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                            .background(if (selected) colors.darkButton else colors.inputBg)
                            .clickable { recurrence = value }.padding(vertical = 10.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(ethosUiText(label), color = if (selected) colors.darkButtonText else colors.text, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
            Spacer(Modifier.height(10.dp))
            EthosTextField(time, { time = it }, "Time (HH:MM)")
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillLightButton("Cancel", onClick = onDismiss, modifier = Modifier.weight(1f))
                PillDarkButton(
                    "Create",
                    onClick = { onCreate(name.ifBlank { "Scheduled task" }, prompt, recurrence, time) },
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
private fun SmallActionInline(text: String, onClick: () -> Unit) {
    val colors = LocalEthosColors.current
    Text(ethosUiText(text), color = colors.blue, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
        modifier = Modifier.clickable(onClick = onClick).padding(horizontal = 6.dp, vertical = 8.dp))
}

@Composable
private fun scheduleSummary(job: JsonObject): String {
    val recurrence = job.str("recurrence").ifBlank { "interval" }
    val time = job.str("time").ifBlank { "—" }
    val timezone = job.str("timezone").ifBlank { "UTC" }
    val next = job.str("next_run_iso").replace('T', ' ').substringBefore('.')
    return listOf(ethosUiText(recurrence.replaceFirstChar { it.uppercase() }), time, timezone, if (next.isBlank()) "" else "${ethosUiText("Next")}: $next")
        .filter(String::isNotBlank).joinToString(" · ")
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
