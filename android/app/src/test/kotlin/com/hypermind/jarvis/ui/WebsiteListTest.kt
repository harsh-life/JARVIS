package com.hypermind.jarvis.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class WebsiteListTest {
    @get:Rule
    val compose = createComposeRule()

    private val removed = mutableListOf<String>()

    private fun show(
        sites: List<String>,
        status: String? = null,
    ) = compose.setContent { Column { WebsiteList(sites, status) { removed += it } } }

    @Test
    fun `each site has its own remove button`() {
        show(listOf("https://a.example", "https://b.example"))
        compose.onNodeWithText("https://a.example").assertIsDisplayed()
        compose.onNodeWithContentDescription("Remove https://b.example").performClick()
        assertEquals(listOf("https://b.example"), removed)
    }

    @Test
    fun `an empty list is said plainly`() {
        show(emptyList())
        compose.onNodeWithText(WEBSITES_NONE).assertIsDisplayed()
    }

    @Test
    fun `an unreachable server is not shown as an empty list`() {
        show(emptyList(), WEBSITES_UNREACHED)
        compose.onNodeWithText(WEBSITES_UNREACHED).assertIsDisplayed()
        compose.onNodeWithText(WEBSITES_NONE).assertDoesNotExist()
    }
}
