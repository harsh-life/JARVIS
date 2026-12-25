package com.hypermind.jarvis.perception

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

/** The one thing the service remembers between reads, and what it never does. */
class LastWindowTest {
    private val nothing: Pair<String?, String?> = null to null
    private val windows = LastWindow { it == "com.wallet.pay" }

    @Test
    fun `an app's own window is remembered, never given for another app`() {
        windows.changed("com.example.notes", "Editor") { "Shopping" }
        assertEquals("Editor" to "Shopping", windows.of("com.example.notes"))
        assertEquals(nothing, windows.of("com.chat"))
    }

    @Test
    fun `a protected app's title is not even looked at, and clears what was kept`() {
        windows.changed("com.example.notes", "Editor") { "Shopping" }
        var looked = false
        windows.changed("com.wallet.pay", "Balance") {
            looked = true
            "Rs 1,234"
        }
        assertFalse(looked)
        assertEquals(nothing, windows.of("com.wallet.pay"))
        assertEquals(nothing, windows.of("com.example.notes"))
    }
}
