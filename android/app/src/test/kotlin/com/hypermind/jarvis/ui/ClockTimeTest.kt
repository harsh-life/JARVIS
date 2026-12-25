package com.hypermind.jarvis.ui

import org.junit.Assert.assertEquals
import org.junit.Test
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

class ClockTimeTest {
    private fun format(pattern: String) =
        SimpleDateFormat(pattern, Locale.UK).apply { timeZone = TimeZone.getTimeZone("Asia/Kolkata") }

    @Test
    fun `a server time is shown in the phone's zone and clock style`() {
        assertEquals("12:57", clockTime("2026-12-25T07:27:06.313202Z", format("HH:mm")))
        assertEquals("1:30", clockTime("2026-12-25T20:00:00+00:00", format("h:mm")))
    }

    @Test
    fun `a time that does not parse is shown as sent`() {
        assertEquals("soon", clockTime("soon", format("HH:mm")))
    }
}
