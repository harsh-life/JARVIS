package com.hypermind.jarvis.auth

import com.hypermind.jarvis.contract.ApprovedSiteList
import com.hypermind.jarvis.contract.ContractJson
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request

/** The websites this user answered "ask once" for (`/approved-sites`, HARD-AI-4): list and remove. */
class SitesApi(
    private val http: OkHttpClient,
    private val api: (String) -> HttpUrl,
) {
    /** Parsed strictly; null when the server refuses. */
    fun list(accessToken: String): List<String>? =
        http
            .newCall(
                Request
                    .Builder()
                    .url(api("approved-sites"))
                    .header("Authorization", "Bearer $accessToken")
                    .get()
                    .build(),
            ).execute()
            .use { response ->
                if (!response.isSuccessful) return null
                val text = response.body?.string().orEmpty()
                ContractJson.decodeFromString(ApprovedSiteList.serializer(), text).items.map { it.site }
            }

    /** Go back to asking every time; one already gone (`404`) counts as removed. */
    fun remove(
        accessToken: String,
        site: String,
    ): Boolean =
        http
            .newCall(
                Request
                    .Builder()
                    .url(api("approved-sites").newBuilder().addQueryParameter("site", site).build())
                    .header("Authorization", "Bearer $accessToken")
                    .delete()
                    .build(),
            ).execute()
            .use { response -> response.isSuccessful || response.code == NOT_FOUND }

    private companion object {
        const val NOT_FOUND = 404
    }
}
