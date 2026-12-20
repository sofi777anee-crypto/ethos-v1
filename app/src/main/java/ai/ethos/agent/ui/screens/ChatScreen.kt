package ai.ethos.agent.ui.screens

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
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import ai.ethos.agent.ui.ChatMessage
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.components.PillDarkButton
import ai.ethos.agent.ui.components.RowDivider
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
) {
    val colors = LocalEthosColors.current
    var input by remember { mutableStateOf("") }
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
                        .clickable { onComingSoon("Model selection is coming in the next milestone.") }
                        .padding(horizontal = 6.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "Ethos Lite",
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
                    onClick = { onComingSoon("Share & Collaborate is coming in the next milestone.") },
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
                    onClick = { onComingSoon("Task options are coming in the next milestone.") },
                )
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
                    Text(
                        text = if (state.isStreaming) state.statusText.ifBlank { "Working…" } else "",
                        color = colors.muted,
                        fontSize = 12.5.sp,
                        maxLines = 1,
                    )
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
                Text(
                    text = message.content,
                    color = colors.text,
                    fontSize = 15.sp,
                    lineHeight = 24.sp,
                )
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
                Text(
                    text = if (message.streaming) message.content + " ▌" else message.content,
                    color = colors.text,
                    fontSize = 15.sp,
                    lineHeight = 24.sp,
                )
            } else if (message.streaming) {
                Spacer(Modifier.height(6.dp))
                Text(
                    text = state.statusText.ifBlank { "Thinking…" },
                    color = colors.muted,
                    fontSize = 14.sp,
                )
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
