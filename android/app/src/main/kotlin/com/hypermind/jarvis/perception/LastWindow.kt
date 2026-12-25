package com.hypermind.jarvis.perception

/**
 * Which activity and title were last in front, for one app only.
 *
 * Nothing is kept for an app the server classifies as sensitive or payment: a
 * window title there can itself be private, and nobody has asked to read it.
 * Switching to such an app also forgets what was kept before.
 */
class LastWindow(
    private val isProtected: (String) -> Boolean,
) {
    private data class Window(
        val packageName: String,
        val activity: String?,
        val title: String?,
    )

    @Volatile
    private var last: Window? = null

    fun changed(
        packageName: String,
        activity: String?,
        title: () -> String?,
    ) {
        last = if (isProtected(packageName)) null else Window(packageName, activity, title())
    }

    /** (activity, title), only if the last change was in [packageName] itself; never another app's. */
    fun of(packageName: String): Pair<String?, String?> =
        last?.takeIf { it.packageName == packageName }?.let { it.activity to it.title } ?: (null to null)
}
