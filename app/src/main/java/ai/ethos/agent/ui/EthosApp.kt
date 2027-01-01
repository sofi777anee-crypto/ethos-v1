package ai.ethos.agent.ui

import android.widget.Toast
import androidx.activity.compose.BackHandler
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
import kotlinx.coroutines.delay

@Composable
fun EthosApp(
    viewModel: EthosViewModel,
    state: EthosUiState,
) {
    val colors = LocalEthosColors.current
    val context = LocalContext.current

    BackHandler(enabled = state.usageOpen) { viewModel.closeUsage() }
    BackHandler(enabled = !state.usageOpen && state.screen == AppScreen.PROFILE) {
        if (state.profileSubpage.isNotBlank()) viewModel.closeProfileSubpage() else viewModel.closeProfile()
    }
    BackHandler(enabled = !state.usageOpen && state.screen == AppScreen.CHAT) {
        viewModel.goHomeFromChat()
    }
    BackHandler(enabled = !state.usageOpen && state.screen == AppScreen.FILES) {
        if (state.editingFile.isNotBlank()) viewModel.closeFileEditor() else viewModel.closeFiles()
    }

    LaunchedEffect(state.toast) {
        val message = state.toast
        if (!message.isNullOrBlank()) {
            Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
            viewModel.consumeToast()
        }
    }

    LaunchedEffect(state.usageOpen) {
        while (state.usageOpen) {
            delay(2_000)
            if (state.usageOpen) viewModel.refreshUsage()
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
                onStartLocal = viewModel::startLocalRuntime,
                onStopLocal = viewModel::stopLocalRuntime,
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
                onOpenFiles = viewModel::openFiles,
                onOpenSubpage = viewModel::openProfileAt,
                onSearchTasks = viewModel::searchTasks,
            )

            AppScreen.FILES -> ai.ethos.agent.ui.screens.FilesScreen(
                state = state,
                onBack = viewModel::closeFiles,
                onCloseEditor = viewModel::closeFileEditor,
                onOpenFile = viewModel::openFile,
                onEditContent = viewModel::updateEditorContent,
                onSaveFile = viewModel::saveEditorFile,
            )

            AppScreen.CHAT -> ChatScreen(
                state = state,
                onBack = viewModel::goHomeFromChat,
                onSend = viewModel::sendMessage,
                onSteer = viewModel::steerCurrentRun,
                onDraftChange = viewModel::updateComposerDraft,
                onStop = viewModel::stopStreaming,
                onRemoveQueued = viewModel::removeQueuedMessage,
                onUpdateQueued = viewModel::updateQueuedMessage,
                onOpenUsage = viewModel::openUsage,
                onToast = viewModel::showToast,
                onChooseModel = viewModel::selectModel,
                onDiscoverModels = viewModel::discoverCustomModels,
                onChooseCustomModel = viewModel::selectCustomModel,
                onStopPreview = viewModel::stopSitePreview,
                onRate = viewModel::rateTask,
                onNewTask = viewModel::createNewTask,
                onOpenFiles = viewModel::openFiles,
                onAttachFile = viewModel::uploadAttachment,
                onOpenScheduled = viewModel::openScheduledFromChat,
                onOpenConnectors = viewModel::openConnectorsFromChat,
                onCopyShareLink = viewModel::copyShareLink,
                onRenameTask = viewModel::renameCurrentTask,
                onToggleTaskFlag = viewModel::toggleCurrentTaskFlag,
                onQuoteTask = viewModel::quoteCurrentTask,
                onDeleteTask = viewModel::deleteCurrentTask,
                onLoadProjects = viewModel::loadProjectsForTaskMenu,
                onAssignProject = viewModel::assignCurrentTaskToProject,
                onCreateProject = { name -> viewModel.createProject(name) },
                onResumeTask = viewModel::resumeTask,
                onConfirmTool = viewModel::confirmPendingTool,
            )

            AppScreen.PROFILE -> ProfileScreen(
                state = state,
                onBack = viewModel::closeProfile,
                onOpenSubpage = viewModel::openProfileSubpage,
                onCloseSubpage = viewModel::closeProfileSubpage,
                onLogout = viewModel::logout,
                onDeleteAccount = viewModel::deleteAccount,
                onOpenUsage = viewModel::openUsage,
                onUpdateName = viewModel::updateProfileName,
                onUpdateEmail = viewModel::updateProfileEmail,
                onUpdatePassword = viewModel::updatePassword,
                onChooseModel = viewModel::selectModel,
                onDiscoverModels = viewModel::discoverCustomModels,
                onChooseCustomModel = viewModel::selectCustomModel,
                onCycleAvatar = viewModel::cycleAvatarColor,
                onSetLanguage = viewModel::updateLanguage,
                onSetAppearance = viewModel::updateAppearance,
                onAddVoice = viewModel::addVoiceWord,
                onRemoveVoice = viewModel::removeVoiceWord,
                onAddKnowledge = viewModel::addKnowledgeItem,
                onEditKnowledge = viewModel::editKnowledgeItem,
                onDeleteKnowledge = viewModel::deleteKnowledgeItem,
                onToggleKnowledge = viewModel::toggleKnowledgeEnabled,
                onToggleKnowledgeItem = viewModel::toggleKnowledgeItem,
                onSearchKnowledge = viewModel::searchKnowledge,
                onTriggerMail = viewModel::triggerMailTask,
                onConfigureEmail = viewModel::configureEmail,
                onSendEmail = viewModel::sendEmail,
                onSyncEmail = viewModel::syncEmail,
                onScanPhoneDevices = viewModel::scanPhoneDevices,
                onRunPhoneCommand = viewModel::runPhoneCommand,
                onSaveIntegrations = viewModel::saveIntegrations,
                onSendIntegration = viewModel::sendIntegrationTest,
                onUseTemplate = viewModel::createTaskFromTemplate,
                onAddWorkflow = viewModel::addWorkflowEmail,
                onRemoveWorkflow = viewModel::removeWorkflowEmail,
                onAddSender = viewModel::addApprovedSender,
                onRemoveSender = viewModel::removeApprovedSender,
                onToggleSkill = viewModel::toggleSkill,
                onCreateSkill = viewModel::createSkill,
                onDeleteSkill = viewModel::deleteSkill,
                onAddConnector = viewModel::addConnector,
                onToggleConnector = viewModel::toggleConnector,
                onRunDataControl = viewModel::runDataControlAction,
                onSetBudget = viewModel::setBudget,
                onProvisionCloudComputer = viewModel::provisionCloudComputer,
                onDestroyCloudComputer = viewModel::destroyCloudComputer,
                onSetCloudPersist = viewModel::setCloudPersist,
                onClearBrowserCookies = viewModel::clearBrowserCookies,
                onClearCache = viewModel::clearCache,
                onCreateScheduledTask = viewModel::createScheduledTask,
                onUpdateScheduledTask = viewModel::updateScheduledTask,
                onToggleScheduledTask = viewModel::toggleScheduledTask,
                onRunScheduledTask = viewModel::runScheduledTask,
                onDeleteScheduledTask = viewModel::deleteScheduledTask,
                onOpenScheduledResult = viewModel::openScheduledResult,
                onLoadAdminBilling = viewModel::loadAdminBilling,
                onSetAccountPlan = viewModel::setAccountPlan,
                onManageApp = viewModel::manageApp,
                onCreateProject = { name, instructions -> viewModel.createProject(name, instructions) },
                onUpdateProject = viewModel::updateProject,
                onAssignProject = viewModel::assignCurrentTaskToProject,
                onDeleteProject = viewModel::deleteProject,
                onAddProjectMemory = viewModel::addProjectMemory,
                onClearProjectMemory = viewModel::clearProjectMemory,
                onOpenTask = viewModel::openTask,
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
