package com.hypermind.jarvis.ui

import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.hypermind.jarvis.contract.ConfirmationText
import com.hypermind.jarvis.contract.PendingAction
import kotlin.math.roundToInt

/** The two ways to say yes to a web read, and the one way to say no. */
class SiteAnswers(
    val everyTime: () -> Unit,
    val once: () -> Unit,
    val decline: () -> Unit,
)

/**
 * A web read put to the user as the character's thought: it pops up under the
 * character, over whichever tab is open. Like [ConfirmationCard], every word
 * comes from [ConfirmationText], i.e. from the server's canonical action; the
 * character says nothing of its own and decides nothing. It is drawn in the
 * activity's own window, not a dialog, so [SecureTouch] covers it too.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ThoughtCloud(
    pending: PendingAction,
    choice: ConfirmationText.SiteChoice,
    answers: SiteAnswers,
    busy: Boolean = false,
) {
    val screen = ConfirmationText.of(pending)
    val appear = remember(pending) { Animatable(START_SCALE) }
    val view = remember { BringIntoViewRequester() }
    LaunchedEffect(pending) {
        view.bringIntoView()
        appear.animateTo(1f)
    }
    val fill = MaterialTheme.colorScheme.surfaceContainerHigh
    val line = BorderStroke(1.dp, MaterialTheme.colorScheme.outline)
    Column(
        modifier =
            Modifier
                .fillMaxWidth()
                .bringIntoViewRequester(view)
                .testTag(THOUGHT_TAG)
                .graphicsLayer {
                    scaleX = appear.value
                    scaleY = appear.value
                    alpha = appear.value
                }.semantics { liveRegion = LiveRegionMode.Polite },
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        // The trail from the character above to its thought.
        Surface(Modifier.size(8.dp).offset(x = (-10).dp), CircleShape, fill, border = line) {}
        Surface(Modifier.size(14.dp).offset(x = 4.dp), CircleShape, fill, border = line) {}
        Surface(Modifier.fillMaxWidth(), CloudShape(PUFF), fill, border = line) {
            Column(
                modifier = Modifier.padding(horizontal = PUFF + 14.dp, vertical = PUFF + 10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(choice.question, style = MaterialTheme.typography.titleMedium)
                choice.details.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
                screen.warning?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                Text(choice.explanation, style = MaterialTheme.typography.bodySmall)
                Text(
                    "This question expires at ${clockTime(pending.expiresAt)}.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Button(enabled = !busy, onClick = answers.everyTime, modifier = Modifier.fillMaxWidth()) {
                    Text(choice.everyTime)
                }
                OutlinedButton(enabled = !busy, onClick = answers.once, modifier = Modifier.fillMaxWidth()) {
                    Text(choice.once)
                }
                TextButton(enabled = !busy, onClick = answers.decline, modifier = Modifier.fillMaxWidth()) {
                    Text(choice.decline)
                }
            }
        }
    }
}

const val THOUGHT_TAG = "thought-cloud"
private const val START_SCALE = 0.85f
private val PUFF = 24.dp

/** A rounded box with uneven round puffs along its edge, joined into one outline. */
class CloudShape(
    private val puff: Dp,
) : Shape {
    override fun createOutline(
        size: Size,
        layoutDirection: LayoutDirection,
        density: Density,
    ): Outline {
        val r = with(density) { puff.toPx() }.coerceAtMost(size.minDimension / 4)
        if (r <= 0f) return Outline.Rectangle(Rect(0f, 0f, size.width, size.height))
        val body = Rect(r, r, size.width - r, size.height - r)
        var cloud = Path().apply { addRoundRect(RoundRect(body, CornerRadius(r))) }
        for ((index, at) in centers(body, r).withIndex()) {
            // Every other puff is smaller; none reaches past the shape's bounds.
            val radius = if (index % 2 == 0) r else r * SMALL
            val circle = Path().apply { addOval(Rect(at, radius)) }
            cloud = Path().apply { op(cloud, circle, PathOperation.Union) }
        }
        return Outline.Generic(cloud)
    }

    /** Once around the body's edge, corners included, evenly spaced along each side. */
    private fun centers(
        body: Rect,
        r: Float,
    ): List<Offset> {
        val corners = listOf(body.topLeft, body.topRight, body.bottomRight, body.bottomLeft)
        return corners.flatMapIndexed { index, from ->
            val to = corners[(index + 1) % corners.size]
            // An even count per side keeps a large puff on every corner.
            val steps = 2 * ((to - from).getDistance() / (r * SPACING * 2)).roundToInt().coerceIn(1, MAX_PAIRS)
            (0 until steps).map { from + (to - from) * (it / steps.toFloat()) }
        }
    }

    private companion object {
        const val SMALL = 0.7f
        const val SPACING = 1.25f
        const val MAX_PAIRS = 12
    }
}
