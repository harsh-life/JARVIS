package com.hypermind.jarvis.permissions

import com.hypermind.jarvis.auth.ApiClient
import com.hypermind.jarvis.auth.EnrollmentLost
import java.io.IOException

/**
 * The user's "ask once" answers for websites, kept by the server and shared by
 * all their devices. `null` or `false` means the server was not reached or
 * refused: nothing changed, and the screen says so.
 */
class ApprovedSites(
    private val api: () -> ApiClient,
    private val accessToken: () -> String,
) {
    fun list(): List<String>? = attempt { api().sites.list(accessToken()) }

    fun remove(site: String): Boolean = attempt { api().sites.remove(accessToken(), site) } == true

    private fun <T> attempt(call: () -> T): T? =
        try {
            call()
        } catch (_: IOException) {
            null
        } catch (_: IllegalArgumentException) {
            null // A listing that does not parse strictly is not shown.
        } catch (_: EnrollmentLost) {
            null
        }
}
