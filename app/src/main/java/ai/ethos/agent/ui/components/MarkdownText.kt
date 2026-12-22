package ai.ethos.agent.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.LinkInteractionListener
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import ai.ethos.agent.ui.theme.LocalEthosColors

/** Small native GFM renderer for chat: paragraphs, headings, lists, quotes, code and inline marks. */
@Composable
fun MarkdownText(
    source: String,
    modifier: Modifier = Modifier,
    streaming: Boolean = false,
    baseFontSize: Int = 15,
    linkResolver: ((String) -> String?)? = null,
) {
    val colors = LocalEthosColors.current
    val uriHandler = LocalUriHandler.current
    val linkListener = remember(uriHandler) {
        object : LinkInteractionListener {
            override fun onClick(link: LinkAnnotation) {
                val url = (link as? LinkAnnotation.Url)?.url ?: return
                runCatching { uriHandler.openUri(url) }
            }
        }
    }
    val linkStyles = remember(colors.blue) {
        TextLinkStyles(style = SpanStyle(color = colors.blue, textDecoration = TextDecoration.Underline))
    }
    val codeBackground = colors.inputBg
    fun format(text: String): AnnotatedString = inlineMarkdown(text, linkStyles, linkListener, codeBackground, linkResolver)
    val blocks = markdownBlocks(source)
    Column(modifier = modifier) {
        blocks.forEachIndexed { index, rawBlock ->
            val block = rawBlock.trimEnd()
            val lines = block.lines()
            if (lines.firstOrNull()?.startsWith("```") == true) {
                val codeLanguage = lines.first().removePrefix("```").trim()
                val body = lines.drop(1).joinToString("\n").removeSuffix("```").trimEnd()
                CodeBlock(body, codeLanguage)
            } else if (block.isBlank()) {
                // Empty markdown block.
            } else if (lines.first().startsWith("#")) {
                val level = lines.first().takeWhile { it == '#' }.length.coerceIn(1, 6)
                val heading = lines.first().drop(level).trim()
                Text(
                    format(heading),
                    modifier = Modifier,
                    style = TextStyle(
                        color = colors.text,
                        fontSize = (24 - level * 2).coerceAtLeast(14).sp,
                        fontWeight = FontWeight.Bold,
                    ),
                )
                if (lines.size > 1) MarkdownText(lines.drop(1).joinToString("\n"), baseFontSize = baseFontSize, linkResolver = linkResolver)
            } else if (lines.all { it.trimStart().startsWith(">") }) {
                Row(modifier = Modifier.fillMaxWidth()) {
                    Box(Modifier.width(3.dp).heightIn(min = 20.dp).background(colors.blue))
                    val quote = lines.joinToString("\n") { it.trimStart().removePrefix(">").trimStart() }
                    Text(
                        format(quote),
                        style = TextStyle(color = colors.muted, fontSize = baseFontSize.sp),
                        modifier = Modifier.weight(1f).padding(start = 10.dp),
                    )
                }
            } else if (lines.all { it.trimStart().matches(Regex("(?:[-*+] |\\d+[.)] ).*")) }) {
                Column {
                    lines.forEach { line ->
                        val trimmed = line.trimStart()
                        val match = Regex("^(?:([-*+])|(\\d+[.)])) (.*)$").matchEntire(trimmed)
                        Row(modifier = Modifier.fillMaxWidth().padding(start = 2.dp, top = 2.dp, bottom = 2.dp)) {
                            Text(match?.groupValues?.get(1)?.ifBlank { null } ?: match?.groupValues?.get(2).orEmpty(), color = colors.muted, fontSize = baseFontSize.sp)
                            Spacer(Modifier.width(8.dp))
                            val item = format(match?.groupValues?.get(3).orEmpty())
                            Text(
                                item,
                                style = TextStyle(color = colors.text, fontSize = baseFontSize.sp, lineHeight = 23.sp),
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }
                }
            } else if (lines.size > 1 && lines.first().trim().startsWith("|") && lines.all { it.trim().startsWith("|") }) {
                Column(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())) {
                    lines.filterNot { line -> line.replace("|", "").replace(":", "").replace("-", "").isBlank() }
                        .forEachIndexed { rowIndex, line ->
                            Row {
                                line.trim().trim('|').split('|').forEach { cell ->
                                    Text(
                                        format(cell.trim()),
                                        style = TextStyle(
                                            color = colors.text,
                                            fontSize = baseFontSize.sp,
                                            fontWeight = if (rowIndex == 0) FontWeight.SemiBold else FontWeight.Normal,
                                        ),
                                        modifier = Modifier.widthIn(min = 76.dp).border(1.dp, colors.softBorder).padding(horizontal = 9.dp, vertical = 7.dp),
                                    )
                                }
                            }
                        }
                }
            } else if (block.trim() == "---" || block.trim() == "***") {
                Spacer(Modifier.fillMaxWidth().padding(vertical = 4.dp).height(1.dp).background(colors.border))
            } else {
                val paragraph = buildAnnotatedString {
                    append(format(block))
                    if (streaming && index == blocks.lastIndex) append(" ▌")
                }
                Text(
                    paragraph,
                    style = TextStyle(color = colors.text, fontSize = baseFontSize.sp, lineHeight = 24.sp),
                )
            }
            if (index < blocks.lastIndex) Spacer(Modifier.height(8.dp))
        }
    }
}

private fun markdownBlocks(source: String): List<String> {
    val lines = source.replace("\r\n", "\n").lines()
    val blocks = mutableListOf<String>()
    val current = mutableListOf<String>()
    var inFence = false
    lines.forEach { line ->
        if (line.trimStart().startsWith("```")) inFence = !inFence
        if (line.isBlank() && !inFence) {
            if (current.isNotEmpty()) {
                blocks += current.joinToString("\n")
                current.clear()
            }
        } else current += line
    }
    if (current.isNotEmpty()) blocks += current.joinToString("\n")
    return blocks
}

@Composable
private fun CodeBlock(code: String, language: String) {
    val colors = LocalEthosColors.current
    Column(
        modifier = Modifier.fillMaxWidth().background(colors.inputBg, RoundedCornerShape(12.dp))
            .border(1.dp, colors.softBorder, RoundedCornerShape(12.dp)).padding(12.dp),
    ) {
        if (language.isNotBlank()) {
            Text(language, color = colors.muted, fontSize = 11.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.height(6.dp))
        }
        Text(
            code,
            color = colors.text,
            fontFamily = FontFamily.Monospace,
            fontSize = 13.sp,
            lineHeight = 19.sp,
            modifier = Modifier.horizontalScroll(rememberScrollState()),
        )
    }
}

private fun inlineMarkdown(
    input: String,
    linkStyles: TextLinkStyles,
    linkListener: LinkInteractionListener,
    codeBackground: Color,
    linkResolver: ((String) -> String?)?,
): AnnotatedString = buildAnnotatedString {
    val pattern = Regex("(`[^`]+`|\\*\\*.+?\\*\\*|__.+?__|~~.+?~~|(?<!\\*)\\*[^*\\n]+\\*(?!\\*)|(?<!_)_[^_\\n]+_(?!_)|\\[[^]]+]\\([^)]+\\)|https?://[^\\s<>()\\[\\]\"]+)")
    var cursor = 0
    pattern.findAll(input).forEach { match ->
        append(input.substring(cursor, match.range.first))
        val raw = match.value
        when {
            raw.startsWith("`") -> {
                pushStyle(SpanStyle(fontFamily = FontFamily.Monospace, background = codeBackground))
                append(raw.drop(1).dropLast(1))
                pop()
            }
            raw.startsWith("**") || raw.startsWith("__") -> {
                pushStyle(SpanStyle(fontWeight = FontWeight.Bold))
                append(raw.drop(2).dropLast(2))
                pop()
            }
            raw.startsWith("~~") -> {
                pushStyle(SpanStyle(textDecoration = TextDecoration.LineThrough))
                append(raw.drop(2).dropLast(2))
                pop()
            }
            raw.startsWith("*") || raw.startsWith("_") -> {
                pushStyle(SpanStyle(fontWeight = FontWeight.Medium))
                append(raw.drop(1).dropLast(1))
                pop()
            }
            raw.startsWith("[") -> {
                val label = raw.substringAfter('[').substringBefore(']')
                val url = raw.substringAfter("](").substringBeforeLast(")").trim('<', '>')
                val resolved = resolveLinkUrl(url, linkResolver)
                if (resolved != null) {
                    pushLink(LinkAnnotation.Url(resolved, linkStyles, linkListener))
                    append(label)
                    pop()
                } else {
                    append(label)
                }
            }
            else -> {
                var url = raw
                var trailing = ""
                while (url.isNotEmpty() && url.last() in ".,;:!?") {
                    trailing = url.last() + trailing
                    url = url.dropLast(1)
                }
                val resolved = resolveLinkUrl(url, linkResolver)
                if (resolved != null) {
                    pushLink(LinkAnnotation.Url(resolved, linkStyles, linkListener))
                    append(url)
                    pop()
                } else {
                    append(url)
                }
                append(trailing)
            }
        }
        cursor = match.range.last + 1
    }
    append(input.substring(cursor))
}

private fun resolveLinkUrl(raw: String, resolver: ((String) -> String?)?): String? {
    val value = raw.trim().trim('<', '>')
    if (value.isBlank()) return null
    if (resolver != null) return resolver(value)
    return when {
        value.startsWith("https://", ignoreCase = true) || value.startsWith("http://", ignoreCase = true) ||
            value.startsWith("mailto:", ignoreCase = true) -> value
        else -> null
    }
}
