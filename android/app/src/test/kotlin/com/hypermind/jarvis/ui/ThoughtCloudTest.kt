package com.hypermind.jarvis.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.hypermind.jarvis.contract.ConfirmationText
import com.hypermind.jarvis.contract.PendingAction
import com.hypermind.jarvis.contract.RiskCategory
import com.hypermind.jarvis.ui.theme.JarvisTheme
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** The character's thought: the exact address, and three answers that each do one thing. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp")
class ThoughtCloudTest {
    @get:Rule
    val compose = createComposeRule()

    private val url = "https://news.example/today?topic=space"
    private val pending =
        PendingAction(
            kind = "tool_operation",
            capability = "net.request",
            riskCategory = RiskCategory.CONSEQUENTIAL,
            toolId = "net.request",
            operation = "get",
            arguments = buildJsonObject { put("url", url) },
            rememberSite = "https://news.example",
            confirmationToken = "ct_sample_token_not_real",
            expiresAt = "2026-12-25T12:00:00Z",
        )
    private val choice = requireNotNull(ConfirmationText.siteChoice(pending))
    private val answered = mutableListOf<String>()
    private var busy by mutableStateOf(false)

    private fun show() =
        compose.setContent {
            JarvisTheme {
                ThoughtCloud(
                    pending,
                    choice,
                    SiteAnswers({ answered += "every" }, { answered += "once" }, { answered += "no" }),
                    busy,
                )
            }
        }

    @Test
    fun `it shows the exact address and each answer does only its own thing`() {
        show()
        compose.onNodeWithTag(THOUGHT_TAG).assertIsDisplayed()
        compose.onNodeWithText("url: \"$url\"").assertIsDisplayed()
        // The phone's own clock, not the server's raw timestamp.
        compose.onNodeWithText("2026-12-25T", substring = true).assertDoesNotExist()
        compose.onNodeWithText(choice.everyTime).performClick()
        compose.onNodeWithText(choice.once).performClick()
        compose.onNodeWithText(choice.decline).performClick()
        assertEquals(listOf("every", "once", "no"), answered)
    }

    @Test
    fun `no answer can be sent twice`() {
        busy = true
        show()
        for (text in listOf(choice.everyTime, choice.once, choice.decline)) {
            compose.onNodeWithText(text).assertIsNotEnabled()
        }
    }

    @Test
    fun `the cloud stays inside its bounds at any size`() {
        for (size in listOf(Size(1080f, 900f), Size(300f, 60f), Size(1f, 1f))) {
            val outline = CloudShape(24.dp).createOutline(size, LayoutDirection.Ltr, Density(2.75f)) as Outline.Generic
            val bounds = outline.path.getBounds()
            assertTrue("$size $bounds", bounds.left >= -1f && bounds.top >= -1f)
            assertTrue("$size $bounds", bounds.right <= size.width + 1f && bounds.bottom <= size.height + 1f)
        }
    }
}
