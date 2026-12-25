package com.hypermind.jarvis.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.hypermind.jarvis.MainActivity
import com.hypermind.jarvis.ui.theme.JarvisTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp")
class SectionTabsTest {
    @get:Rule
    val compose = createComposeRule()

    private val chosen = mutableListOf<Int>()

    /** As wide as the main screen's column on a common phone. */
    private fun show(fontScale: Float) =
        compose.setContent {
            JarvisTheme {
                CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, fontScale)) {
                    Box(Modifier.width(371.dp)) { SectionTabs(MainActivity.TABS, 0) { chosen += it } }
                }
            }
        }

    private fun assertWholeWords(title: String) {
        val results = mutableListOf<TextLayoutResult>()
        val node = compose.onNodeWithText(title, useUnmergedTree = true).fetchSemanticsNode()
        node.config[SemanticsActions.GetTextLayoutResult].action!!(results)
        val layout = results.single()
        assertFalse(title, layout.hasVisualOverflow)
        for (line in 0 until layout.lineCount - 1) {
            assertTrue("$title is split inside a word", title[layout.getLineEnd(line) - 1] == ' ')
        }
    }

    /** Every tab in sight, inside the row, its words whole. */
    private fun assertAllShown() {
        for (title in MainActivity.TABS) {
            compose.onNodeWithText(title).assertIsDisplayed()
            assertWholeWords(title)
            val right =
                compose
                    .onNodeWithText(title)
                    .fetchSemanticsNode()
                    .boundsInRoot.right
            assertTrue("$title runs off the screen", right / compose.density.density <= 371.5f)
        }
    }

    @Test
    fun `every tab is on one line with its words whole`() {
        show(fontScale = 1f)
        assertAllShown()
        val bottoms =
            MainActivity.TABS.map {
                compose
                    .onNodeWithText(it)
                    .fetchSemanticsNode()
                    .boundsInRoot.bottom
            }
        assertEquals(1, bottoms.distinct().size)
        compose.onNodeWithText(MainActivity.TABS[0]).assertIsSelected()
    }

    @Test
    fun `with large text no tab is split or out of sight`() {
        show(fontScale = 2f)
        assertAllShown()
        compose.onNodeWithText(MainActivity.TABS.last()).performClick()
        assertEquals(listOf(MainActivity.TABS.lastIndex), chosen)
    }
}
