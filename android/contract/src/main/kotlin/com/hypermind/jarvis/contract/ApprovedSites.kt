package com.hypermind.jarvis.contract

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * The sites this user answered "ask once" for (`GET /approved-sites`,
 * HARD-AI-4). Strict mirrors, held to `shared/android/grant_samples.json`. The
 * phone can only list and remove them; one is added by approving a request.
 */
@Serializable
data class ApprovedSite(
    val site: String,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class ApprovedSiteList(
    val items: List<ApprovedSite>,
)
