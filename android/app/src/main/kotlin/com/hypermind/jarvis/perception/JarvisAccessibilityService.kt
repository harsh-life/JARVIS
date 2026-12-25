package com.hypermind.jarvis.perception

import android.accessibilityservice.AccessibilityService
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.concurrent.Executor
import kotlin.coroutines.resume

/**
 * The Accessibility service (adapted from the donor's
 * `HypermindAccessibilityService`, docs/23 §2).
 *
 * Kept from the donor: it holds no logic and reads **on demand** — it
 * subscribes only to window-state changes (app switches), never to the
 * per-frame content-changed firehose that bogged the donor's test devices
 * down, and does no per-event work beyond remembering which activity and
 * title are in front ([LastWindow]; not for a sensitive or payment app).
 *
 * Not kept: the donor's tier ladder that sent a screenshot when the tree was
 * empty. Here a screenshot is never a fallback (docs/23 §6); the ladder is
 * [ScreenPerception], and a screenshot is its own operation.
 *
 * It decides nothing. Whether a read may happen was decided by the server and
 * re-checked by the device guard before anything calls into it.
 */
class JarvisAccessibilityService : AccessibilityService() {
    private val lastWindow = LastWindow { isProtected(it) }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        listeners.forEach { it() }
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event?.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return
        val pkg = event.packageName?.toString() ?: return
        lastWindow.changed(pkg, event.className?.toString()) { event.text?.firstOrNull()?.toString() }
    }

    override fun onInterrupt() = Unit

    override fun onDestroy() {
        if (instance === this) instance = null
        listeners.forEach { it() }
        super.onDestroy()
    }

    fun foreground(): ForegroundWindow? {
        val root = rootInActiveWindow ?: return null
        val pkg = root.packageName?.toString() ?: return null
        val (activity, title) = lastWindow.of(pkg)
        return ForegroundWindow(pkg, activity, title, NodeInfoAdapter(root))
    }

    /** `accessibility.global_action` — the closed set the mapping allows. */
    fun globalAction(name: String): Boolean {
        val code =
            when (name) {
                "back" -> GLOBAL_ACTION_BACK
                "home" -> GLOBAL_ACTION_HOME
                "recents" -> GLOBAL_ACTION_RECENTS
                "notifications" -> GLOBAL_ACTION_NOTIFICATIONS
                else -> return false
            }
        return performGlobalAction(code)
    }

    /**
     * `android.intent.launch_activity` — the named package's own launcher
     * entry point, nothing else: no arbitrary component, action or extras.
     */
    fun launch(packageName: String): Boolean {
        val intent = packageManager.getLaunchIntentForPackage(packageName) ?: return false
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return try {
            startActivity(intent)
            true
        } catch (ignored: ActivityNotFoundException) {
            false
        }
    }

    /** What one screenshot attempt produced. */
    sealed interface Capture {
        /** A transient bitmap; the caller must recycle it. */
        class Frame(
            val bitmap: Bitmap,
        ) : Capture

        /** The window is FLAG_SECURE: the platform refused, as it should. */
        data object SecureWindow : Capture

        /** Too old a platform, too soon after the last capture, or an error. */
        data object Unavailable : Capture
    }

    /**
     * One screenshot attempt of the default display (API 30+). Never retried
     * here: a refusal is reported, not worked around.
     */
    suspend fun capture(): Capture {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return Capture.Unavailable
        return suspendCancellableCoroutine { cont ->
            try {
                takeScreenshot(
                    Display.DEFAULT_DISPLAY,
                    Executor { it.run() },
                    object : TakeScreenshotCallback {
                        override fun onSuccess(result: ScreenshotResult) {
                            val buffer = result.hardwareBuffer
                            val bitmap =
                                try {
                                    Bitmap
                                        .wrapHardwareBuffer(
                                            buffer,
                                            result.colorSpace,
                                        )?.copy(Bitmap.Config.ARGB_8888, false)
                                } finally {
                                    buffer.close()
                                }
                            val outcome = bitmap?.let { Capture.Frame(it) } ?: Capture.Unavailable
                            if (cont.isActive) cont.resume(outcome) else bitmap?.recycle()
                        }

                        override fun onFailure(errorCode: Int) {
                            val outcome =
                                if (errorCode ==
                                    ERROR_TAKE_SCREENSHOT_SECURE_WINDOW
                                ) {
                                    Capture.SecureWindow
                                } else {
                                    Capture.Unavailable
                                }
                            if (cont.isActive) cont.resume(outcome)
                        }
                    },
                )
            } catch (ignored: IllegalStateException) {
                if (cont.isActive) cont.resume(Capture.Unavailable)
            } catch (ignored: SecurityException) {
                if (cont.isActive) cont.resume(Capture.Unavailable)
            }
        }
    }

    companion object {
        @Volatile
        var instance: JarvisAccessibilityService? = null
            private set

        /** Whether an app is classified sensitive or payment (the app graph supplies the cached policy). */
        @Volatile
        var isProtected: (String) -> Boolean = { false }

        private val listeners = java.util.concurrent.CopyOnWriteArrayList<() -> Unit>()

        /** Called when the service connects or goes away (platform status). */
        fun onAvailabilityChanged(listener: () -> Unit) {
            listeners += listener
        }

        /** The [ScreenSource] backed by whichever instance is connected. */
        val screen: ScreenSource =
            object : ScreenSource {
                override val available: Boolean get() = instance != null

                override fun foreground(): ForegroundWindow? = instance?.foreground()
            }
    }
}

/** The thin adapter from the platform node to [A11yNode]. */
private class NodeInfoAdapter(
    private val info: AccessibilityNodeInfo,
) : A11yNode {
    override val className: String? get() = info.className?.toString()
    override val text: String? get() = info.text?.toString()
    override val contentDescription: String? get() = info.contentDescription?.toString()
    override val viewId: String? get() = info.viewIdResourceName
    override val bounds: List<Int>
        get() = Rect().also(info::getBoundsInScreen).let { listOf(it.left, it.top, it.right, it.bottom) }
    override val clickable: Boolean get() = info.isClickable
    override val editable: Boolean get() = info.isEditable
    override val scrollable: Boolean get() = info.isScrollable
    override val enabled: Boolean get() = info.isEnabled
    override val checkable: Boolean get() = info.isCheckable
    override val checked: Boolean get() = info.isChecked
    override val selected: Boolean get() = info.isSelected
    override val password: Boolean get() = info.isPassword
    override val visible: Boolean get() = info.isVisibleToUser
    override val focused: Boolean get() = info.isFocused
    override val childCount: Int get() = info.childCount

    override fun child(index: Int): A11yNode? = info.getChild(index)?.let(::NodeInfoAdapter)

    override fun perform(action: NodeAction): Boolean =
        when (action) {
            NodeAction.Click -> info.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            is NodeAction.Scroll ->
                SCROLLS[action.direction]?.let { info.performAction(it.id) } ?: false
            is NodeAction.SetText ->
                info.performAction(
                    AccessibilityNodeInfo.ACTION_SET_TEXT,
                    Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, action.text)
                    },
                )
        }

    private companion object {
        val SCROLLS =
            mapOf(
                "up" to AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_UP,
                "down" to AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_DOWN,
                "left" to AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_LEFT,
                "right" to AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_RIGHT,
            )
    }
}
