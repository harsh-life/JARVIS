package com.hypermind.jarvis.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import com.hypermind.jarvis.auth.ApiClient
import com.hypermind.jarvis.permissions.ApprovedSites
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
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

    @Test
    fun `a site allowed while the list is open appears in it`() {
        val server = MockWebServer().apply { start() }
        val approved = """{"items": [{"site": "https://a.example", "created_at": "2026-01-01T00:00:00Z"}]}"""
        listOf("""{"items": []}""", approved).forEach { server.enqueue(MockResponse().setBody(it)) }
        val sites = ApprovedSites({ ApiClient(OkHttpClient(), server.url("/").toString()) }, { "token-1" })
        val task = mutableIntStateOf(0)
        compose.setContent { Column { Websites(sites, task.intValue) } }
        compose.waitUntil(WAIT_MS) { server.requestCount == 1 }
        compose.onNodeWithText(WEBSITES_NONE).assertIsDisplayed()

        task.intValue = 1
        compose.waitUntil(WAIT_MS) {
            compose.onAllNodesWithText("https://a.example").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText(WEBSITES_NONE).assertDoesNotExist()
        server.shutdown()
    }

    private companion object {
        const val WAIT_MS = 5_000L
    }
}
