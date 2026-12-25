package com.hypermind.jarvis.permissions

import com.hypermind.jarvis.auth.ApiClient
import com.hypermind.jarvis.contract.ContractJson
import kotlinx.serialization.json.jsonObject
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The websites answered "ask once" for, against the server's own shapes. */
class ApprovedSitesTest {
    private val shared = File(requireNotNull(System.getProperty("jarvis.shared.dir")))
    private val samples = ContractJson.parseToJsonElement(shared.resolve("grant_samples.json").readText()).jsonObject
    private val server = MockWebServer().apply { start() }
    private val sites =
        ApprovedSites({ ApiClient(OkHttpClient(), server.url("/").toString()) }, { "token-1" })

    @After
    fun stop() = server.shutdown()

    private fun answer(
        code: Int,
        body: String = "",
    ) = server.enqueue(MockResponse().setResponseCode(code).setBody(body))

    @Test
    fun `the list is the server's`() {
        answer(200, samples.getValue("approved_site_list").toString())
        assertEquals(listOf("https://news.example", "https://wiki.example:8443"), sites.list())
        val request = server.takeRequest()
        assertEquals("/api/v1/approved-sites", request.path)
        assertEquals("Bearer token-1", request.getHeader("Authorization"))
    }

    @Test
    fun `removing names exactly that site, and one already gone counts as removed`() {
        answer(204)
        answer(404, "{}")
        assertTrue(sites.remove("https://wiki.example:8443"))
        assertTrue(sites.remove("https://wiki.example:8443"))
        val request = server.takeRequest()
        assertEquals("DELETE", request.method)
        assertEquals("https://wiki.example:8443", request.requestUrl?.queryParameter("site"))
    }

    @Test
    fun `a refusal or a malformed list is never shown as an empty list or a removal`() {
        answer(503, "{}")
        answer(200, """{"items": [{"host": "x"}]}""")
        answer(503, "{}")
        assertNull(sites.list())
        assertNull(sites.list())
        assertFalse(sites.remove("https://news.example"))
    }
}
