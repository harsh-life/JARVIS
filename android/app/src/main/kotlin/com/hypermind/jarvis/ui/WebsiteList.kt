package com.hypermind.jarvis.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import com.hypermind.jarvis.permissions.ApprovedSites
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * [WebsiteList], as the server keeps it. Read again whenever [changed] does: the
 * question can be answered while this list is on screen, and it must not go on
 * saying "None" about a site just allowed.
 */
@Composable
fun Websites(
    approved: ApprovedSites,
    changed: Any?,
) {
    val scope = rememberCoroutineScope()
    var sites by remember { mutableStateOf(emptyList<String>()) }
    var status by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        val listed = withContext(Dispatchers.IO) { approved.list() }
        if (listed != null) sites = listed
        status = if (listed == null) WEBSITES_UNREACHED else null
    }
    LaunchedEffect(changed) { load() }
    WebsiteList(sites, status) { site ->
        scope.launch {
            if (withContext(Dispatchers.IO) { approved.remove(site) }) load() else status = WEBSITES_UNREACHED
        }
    }
}

/** The websites answered "ask once" for. Removing one goes back to asking every time. */
@Composable
fun WebsiteList(
    sites: List<String>,
    status: String?,
    onRemove: (String) -> Unit,
) {
    Text(WEBSITES_TITLE, style = MaterialTheme.typography.titleMedium)
    if (sites.isNotEmpty() || status == null) {
        Text(if (sites.isEmpty()) WEBSITES_NONE else WEBSITES_TEXT, style = MaterialTheme.typography.bodySmall)
    }
    status?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
    sites.forEach { site ->
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(site, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            TextButton(
                onClick = { onRemove(site) },
                modifier = Modifier.semantics { contentDescription = "Remove $site" },
            ) { Text("Remove") }
        }
    }
}

internal const val WEBSITES_TITLE = "Websites JARVIS may read without asking"
internal const val WEBSITES_NONE = "None. When JARVIS asks to read a page, \"ask once\" adds its site here."
internal const val WEBSITES_TEXT =
    "You chose \"ask once\" for these, on any of your devices. Remove one to be asked every time again."
internal const val WEBSITES_UNREACHED = "Your server could not be reached, so this list may be out of date."
