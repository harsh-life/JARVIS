package com.hypermind.jarvis.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp

/**
 * The app's sections. Each tab is as wide as its longest word, so a name wraps
 * between words and never inside one (Material's equal-width tabs split
 * "App permissions" in three). With large text the tabs go on to a second line,
 * so none is ever out of sight.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SectionTabs(
    titles: List<String>,
    selected: Int,
    onSelect: (Int) -> Unit,
) {
    val color = MaterialTheme.colorScheme.primary
    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surface)) {
        FlowRow(
            modifier = Modifier.fillMaxWidth().selectableGroup(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            titles.forEachIndexed { index, title ->
                val chosen = index == selected
                Box(
                    modifier =
                        Modifier
                            .fillMaxRowHeight()
                            .heightIn(min = 48.dp)
                            .selectable(selected = chosen, role = Role.Tab) { onSelect(index) }
                            .drawBehind {
                                val line = 3.dp.toPx()
                                if (chosen) drawRect(color, Offset(0f, size.height - line), Size(size.width, line))
                            }.padding(horizontal = 8.dp, vertical = 12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        title,
                        modifier = Modifier.width(IntrinsicSize.Min),
                        color = color,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.titleSmall,
                    )
                }
            }
        }
        HorizontalDivider()
    }
}
