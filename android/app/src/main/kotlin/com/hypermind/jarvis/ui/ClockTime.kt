package com.hypermind.jarvis.ui

import android.text.format.DateFormat
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import java.time.OffsetDateTime
import java.time.format.DateTimeParseException
import java.util.Date

/** A server time as this phone's clock shows it: its time zone, and its 12- or 24-hour setting. */
@Composable
fun clockTime(iso: String): String {
    val context = LocalContext.current
    return remember(iso, context) { clockTime(iso, DateFormat.getTimeFormat(context)) }
}

/** A time that does not parse is shown as the server sent it. */
internal fun clockTime(
    iso: String,
    format: java.text.DateFormat,
): String =
    try {
        format.format(Date(OffsetDateTime.parse(iso).toInstant().toEpochMilli()))
    } catch (_: DateTimeParseException) {
        iso
    }
