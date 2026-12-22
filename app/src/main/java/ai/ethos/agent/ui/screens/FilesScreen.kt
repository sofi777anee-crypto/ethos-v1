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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Save
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.EthosUiState
import ai.ethos.agent.ui.WorkspaceFile
import ai.ethos.agent.ui.components.EthosIconButton
import ai.ethos.agent.ui.theme.LocalEthosColors
import ai.ethos.agent.ui.theme.ethosUiText

@Composable
fun FilesScreen(
    state: EthosUiState,
    onBack: () -> Unit,
    onCloseEditor: () -> Unit,
    onOpenFile: (String) -> Unit,
    onEditContent: (String) -> Unit,
    onSaveFile: () -> Unit,
) {
    val colors = LocalEthosColors.current
    val editing = state.editingFile.isNotBlank()

    Column(modifier = Modifier.fillMaxSize().background(colors.bg)) {
        Row(
            modifier = Modifier.fillMaxWidth().height(54.dp).padding(horizontal = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            EthosIconButton(
                icon = Icons.AutoMirrored.Filled.ArrowBack,
                contentDescription = if (editing) "Back to files" else "Back to tasks",
                onClick = if (editing) onCloseEditor else onBack,
            )
            Text(
                text = if (editing) state.editingFile else "Library",
                color = colors.text,
                fontSize = 17.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
            if (editing) {
                EthosIconButton(
                    icon = Icons.Default.Save,
                    contentDescription = "Save file",
                    onClick = onSaveFile,
                    tint = colors.blue,
                )
            } else {
                Spacer(Modifier.size(34.dp))
            }
        }

        if (editing) {
            if (state.editorLoading) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = colors.blue)
                }
            } else {
                BasicTextField(
                    value = state.editorContent,
                    onValueChange = onEditContent,
                    textStyle = TextStyle(color = colors.text, fontSize = 14.sp, lineHeight = 20.sp),
                    cursorBrush = SolidColor(colors.blue),
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(horizontal = 14.dp, vertical = 8.dp)
                        .clip(RoundedCornerShape(14.dp))
                        .background(colors.surface)
                        .border(1.dp, colors.border, RoundedCornerShape(14.dp))
                        .padding(14.dp),
                )
            }
        } else if (state.loading) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = colors.blue)
            }
        } else if (state.files.isEmpty()) {
            Column(
                modifier = Modifier.fillMaxSize(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Icon(Icons.Default.Description, contentDescription = null, tint = colors.muted, modifier = Modifier.size(44.dp))
                Spacer(Modifier.height(12.dp))
                Text(ethosUiText("No files yet"), color = colors.text, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                Text(ethosUiText("Files created by Ethos appear here."), color = colors.muted, fontSize = 13.sp)
            }
        } else {
            LazyColumn(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp)) {
                items(state.files, key = { it.name }) { file -> FileRow(file, onOpenFile) }
            }
        }
    }
}

@Composable
private fun FileRow(file: WorkspaceFile, onOpenFile: (String) -> Unit) {
    val colors = LocalEthosColors.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(bottom = 8.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(colors.surface)
            .border(1.dp, colors.softBorder, RoundedCornerShape(14.dp))
            .clickable { onOpenFile(file.name) }
            .padding(horizontal = 14.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Default.Description, contentDescription = null, tint = colors.muted, modifier = Modifier.size(20.dp))
        Column(modifier = Modifier.weight(1f).padding(start = 12.dp)) {
            Text(file.name, color = colors.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Text(formatSize(file.size), color = colors.muted, fontSize = 12.sp)
        }
        Text(ethosUiText("›"), color = colors.muted, fontSize = 22.sp)
    }
}

private fun formatSize(size: Long): String = when {
    size < 1024 -> "$size B"
    size < 1024 * 1024 -> "${size / 1024} KB"
    else -> "%.1f MB".format(size / (1024.0 * 1024.0))
}
