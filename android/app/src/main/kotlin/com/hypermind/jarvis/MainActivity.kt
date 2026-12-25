package com.hypermind.jarvis

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.hypermind.jarvis.auth.ApiClient
import com.hypermind.jarvis.auth.BiometricPresence
import com.hypermind.jarvis.channel.ChannelService
import com.hypermind.jarvis.channel.ChannelState
import com.hypermind.jarvis.contract.AgentList
import com.hypermind.jarvis.contract.ConfirmationText
import com.hypermind.jarvis.contract.MappingState
import com.hypermind.jarvis.contract.VoiceConfigView
import com.hypermind.jarvis.contract.VoicePlacement
import com.hypermind.jarvis.overlay.AppForeground
import com.hypermind.jarvis.overlay.OverlayController
import com.hypermind.jarvis.permissions.ApprovedSites
import com.hypermind.jarvis.permissions.GridSync
import com.hypermind.jarvis.presentation.PresentationText
import com.hypermind.jarvis.presentation.VoiceActivity
import com.hypermind.jarvis.presentation.character.IntensityPolicy
import com.hypermind.jarvis.presentation.ui.Character
import com.hypermind.jarvis.presentation.ui.CharacterGallery
import com.hypermind.jarvis.presentation.ui.CharacterIntensityPicker
import com.hypermind.jarvis.push.PushRegistrar
import com.hypermind.jarvis.reminders.RunOffer
import com.hypermind.jarvis.tasks.TaskTracker
import com.hypermind.jarvis.ui.AgentsPanel
import com.hypermind.jarvis.ui.AppGrid
import com.hypermind.jarvis.ui.BrandHeader
import com.hypermind.jarvis.ui.DeviceStatusPanel
import com.hypermind.jarvis.ui.GridRows
import com.hypermind.jarvis.ui.InstalledApps
import com.hypermind.jarvis.ui.PanelContent
import com.hypermind.jarvis.ui.RemovePhoneButton
import com.hypermind.jarvis.ui.RunOfferCard
import com.hypermind.jarvis.ui.SecureTouch
import com.hypermind.jarvis.ui.SiteAnswers
import com.hypermind.jarvis.ui.StatusHeader
import com.hypermind.jarvis.ui.TaskPanel
import com.hypermind.jarvis.ui.TaskPanelActions
import com.hypermind.jarvis.ui.ThoughtCloud
import com.hypermind.jarvis.ui.UserActionIntents
import com.hypermind.jarvis.ui.VoiceControls
import com.hypermind.jarvis.ui.Websites
import com.hypermind.jarvis.ui.theme.JarvisTheme
import com.hypermind.jarvis.voice.AndroidOnDeviceRecognizer
import com.hypermind.jarvis.voice.AndroidSpeechEngine
import com.hypermind.jarvis.voice.RecognizerError
import com.hypermind.jarvis.voice.Speaker
import com.hypermind.jarvis.voice.SpeechInput
import com.hypermind.jarvis.voice.VoiceMessages
import com.hypermind.jarvis.voice.VoicePresence
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException

// A FragmentActivity (still a ComponentActivity for Compose) so the platform
// biometric prompt can attach to it for step-up (docs/23 §3).
class MainActivity : FragmentActivity() {
    private val notice = mutableStateOf<String?>(null)
    private val draft = mutableStateOf<String?>(null)
    private val runOffer = mutableStateOf<RunOffer?>(null)
    private val requestNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    // docs/27: push-to-talk on this phone's own recognizer; system TTS for results.
    private var speech: SpeechInput? = null
    private var speaker: Speaker? = null
    private val requestMicrophone =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) speech?.start() else notice.value = VoiceMessages.of(RecognizerError.PERMISSION)
        }

    private fun listen() {
        val granted =
            ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
                PackageManager.PERMISSION_GRANTED
        (application as JarvisApplication).character.onActivity()
        if (granted) speech?.start() else requestMicrophone.launch(Manifest.permission.RECORD_AUDIO)
    }

    override fun onPause() {
        // Interruption: the microphone never stays open behind another app.
        speech?.cancel()
        speaker?.stop()
        super.onPause()
    }

    override fun onDestroy() {
        (application as JarvisApplication).graph.reportVoice(VoiceActivity.NONE)
        speech?.release()
        speaker?.shutdown()
        super.onDestroy()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        notice.value = intent?.getStringExtra(EXTRA_NOTICE)
        takeDraft(intent)
        takeRunOffer(intent)
        val app = application as JarvisApplication
        speech = SpeechInput(AndroidOnDeviceRecognizer(this), VoiceConfigView.DEFAULT.maxTranscriptChars) {}
        speaker =
            Speaker(
                AndroidSpeechEngine(this),
                enabled = { app.graph.voiceSettings.speakResults },
                maxChars = VoiceConfigView.DEFAULT.maxTtsChars,
            )
        // The status line shows while the microphone is open or recognizing (display only).
        speech?.let { input ->
            lifecycleScope.launch { input.state.collect { app.graph.reportVoice(VoicePresence.of(it)) } }
        }
        setContent {
            JarvisTheme {
                Scaffold(modifier = Modifier.fillMaxSize()) { padding ->
                    Column(
                        modifier = Modifier.padding(padding).verticalScroll(rememberScrollState()).padding(20.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        BrandHeader()
                        CharacterPortrait(app)
                        notice.value?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
                        when (val mapping = app.mapping) {
                            is MappingState.Invalid ->
                                Text(
                                    "Device actions disabled: ${mapping.reason}",
                                    color = MaterialTheme.colorScheme.error,
                                )
                            is MappingState.Valid -> Setup(app)
                        }
                    }
                }
            }
        }
    }

    override fun onContentChanged() {
        super.onContentChanged()
        // Approvals are made here: refuse touches while another app's window
        // obscures this one (tapjacking), so a pending action cannot be
        // approved through an overlay drawn on top of the confirmation card.
        SecureTouch.protect(findViewById(android.R.id.content))
    }

    override fun onStart() {
        super.onStart()
        // The overlay steps aside while JARVIS's own screen is in front.
        AppForeground.started()
    }

    override fun onStop() {
        AppForeground.stopped()
        super.onStop()
    }

    override fun onResume() {
        super.onResume()
        // Inputs without callbacks (platform availability, enrollment, push) are re-read on return.
        (application as JarvisApplication).graph.refreshPresentation()
        // Opening JARVIS is local activity: the character wakes if it was sleepy (OD-CHAR-4).
        (application as JarvisApplication).character.onActivity()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        notice.value = intent.getStringExtra(EXTRA_NOTICE)
        takeDraft(intent)
        takeRunOffer(intent)
    }

    /**
     * docs/22 §2: "start task" on a reminder pre-fills the task box — nothing is
     * sent. The intent names only a delivery id; the words come from this app's
     * own record of reminders it received, so another app launching this
     * (exported) activity cannot put its text in the box.
     */
    private fun takeDraft(intent: Intent?) {
        val deliveryId = intent?.getStringExtra(EXTRA_REMINDER_DELIVERY) ?: return
        val app = application as JarvisApplication
        if (app.mapping !is MappingState.Valid) return
        val text =
            app.graph.reminderDrafts
                .lookup(deliveryId)
                ?.take(MAX_DRAFT_CHARS) ?: return
        if (text.isBlank()) return
        draft.value = text
        notice.value = getString(R.string.reminder_draft_notice)
    }

    /**
     * docs/29 §17.1: "Run agent" on an agent's reminder opens the app on an
     * offer — nothing runs until the user presses Run. As for drafts, the
     * intent names only a delivery id; the agent and the words come from this
     * app's own record of reminders it received.
     */
    private fun takeRunOffer(intent: Intent?) {
        val deliveryId = intent?.getStringExtra(EXTRA_REMINDER_RUN) ?: return
        val app = application as JarvisApplication
        if (app.mapping !is MappingState.Valid) return
        val offer = RunOffer.of(deliveryId, app.graph.reminderDrafts) ?: return
        runOffer.value = offer
        notice.value = getString(R.string.reminder_run_notice)
    }

    @Composable
    private fun Setup(app: JarvisApplication) {
        val graph = app.graph
        val scope = rememberCoroutineScope()
        val state by graph.channel.state.collectAsState()
        // The graph's own flow, not a copy taken once: a finished sign-in (seen
        // on return to the app) and a removal both switch this screen at once.
        val enrolled by graph.enrollment.collectAsState()
        var server by remember { mutableStateOf(graph.store.serverUrl.orEmpty()) }

        if (!enrolled || state is ChannelState.Revoked) {
            OutlinedTextField(
                value = server,
                onValueChange = { server = it },
                label = { Text("Your JARVIS server (https://…)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Button(onClick = {
                val valid = ApiClient.validServerUrl(server)
                if (valid == null) {
                    notice.value = "Enter the https:// address of your server."
                    return@Button
                }
                graph.store.serverUrl = valid
                scope.launch {
                    val url =
                        withContext(Dispatchers.IO) {
                            try {
                                graph.login.begin()
                            } catch (ignored: IOException) {
                                null
                            }
                        }
                    if (url == null) {
                        notice.value = "Could not reach the server."
                    } else {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    }
                }
            }) { Text("Sign in with Google") }
            return
        }

        val presentation by graph.presentation.collectAsState()
        var tab by rememberSaveable { mutableStateOf(0) }
        // OD-CHAR-4: the character presents JARVIS's operational activity as the server scores it.
        // Asked for only while this screen is in front; a change in the current task asks sooner.
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        LaunchedEffect(Unit) {
            lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
                CharacterActivityFeed.run(
                    intervalMillis = app.character.pollIntervalMillis,
                    nudges = graph.taskTracker.snapshot.drop(1),
                    clock = SystemClock::elapsedRealtime,
                    fetch = {
                        withContext(Dispatchers.IO) { graph.api().activity.report(graph.sessions.accessToken().first) }
                    },
                    onReport = app.character::onActivityReport,
                )
            }
        }
        SiteQuestion(app)
        // The one status line, on every tab (docs/23 §7).
        StatusHeader(presentation) { action -> onUserAction(graph, action) }
        TabRow(selectedTabIndex = tab) {
            TABS.forEachIndexed { index, title ->
                Tab(selected = tab == index, onClick = { tab = index }, text = { Text(title) })
            }
        }
        when (tab) {
            TAB_TASKS -> TaskSurface(app)
            TAB_AGENTS -> AgentsSurface(app) { tab = TAB_TASKS }
            TAB_PHONE -> {
                Text("Server: ${graph.store.serverUrl}", style = MaterialTheme.typography.bodySmall)
                when (state) {
                    is ChannelState.Stopped, is ChannelState.UpdateRequired, is ChannelState.Revoked ->
                        Button(onClick = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                requestNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                            }
                            graph.connection.wanted = true
                            ChannelService.start(this)
                        }) { Text("Connect") }
                    else ->
                        OutlinedButton(onClick = {
                            graph.connection.wanted = false
                            ChannelService.stop(this)
                        }) { Text("Disconnect") }
                }
                DeviceStatusPanel(presentation.deviceContext) { action -> onUserAction(graph, action) }
            }
            TAB_PERMISSIONS -> {
                val task by graph.taskTracker.snapshot.collectAsState()
                Websites(remember { ApprovedSites(graph::api) { graph.sessions.accessToken().first } }, task)
                Grid(app)
            }
            else -> {
                if (graph.pushOffered) PushToggle(app)
                OverlayToggle(app)
                RemovePhone(app)
                if (BuildConfig.DEBUG) CharacterPreview(app)
            }
        }
    }

    /**
     * OD-CHAR-1/2: the character, above the status line. It shows the
     * expression its controller decided (default until the current
     * interaction or a verified event selects another), at the intensity
     * decided with it; the status line below stays the one account of what
     * JARVIS is doing.
     */
    @Composable
    private fun CharacterPortrait(app: JarvisApplication) {
        val character = app.character
        val presented by character.presented.collectAsState()
        Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
            Character(
                expression = presented.expression,
                profile = character.profile,
                settings = character.settings,
                intensity = presented.intensity,
            )
        }
    }

    /**
     * Debug builds only: preview each of the character's states, at a chosen intensity (5 unless
     * chosen), on the live character above (pinned until reset; nothing else changes).
     */
    @Composable
    private fun CharacterPreview(app: JarvisApplication) {
        val character = app.character
        val presented by character.presented.collectAsState()
        var intensity by remember { mutableIntStateOf(IntensityPolicy.NEUTRAL) }
        CharacterGallery(
            profile = character.profile,
            selected = presented.expression,
            onSelect = { character.preview(it, intensity) },
        )
        CharacterIntensityPicker(
            selected = presented.intensity,
            onSelect = {
                intensity = it
                character.preview(presented.expression, it)
            },
        )
        OutlinedButton(onClick = { character.reset() }) { Text("Back to the live character") }
    }

    /** docs/29 (Phase 4): the owner's agents; Run sends the owner's own request, then shows it on Tasks. */
    @Composable
    private fun AgentsSurface(
        app: JarvisApplication,
        onStarted: () -> Unit,
    ) {
        val graph = app.graph
        val scope = rememberCoroutineScope()
        val snapshot by graph.taskTracker.snapshot.collectAsState()
        val busy by graph.taskTracker.busy.collectAsState()
        var list by remember { mutableStateOf<AgentList?>(null) }
        var version by remember { mutableStateOf(0) }
        LaunchedEffect(version) {
            list =
                withContext(Dispatchers.IO) {
                    try {
                        graph.api().agents.listAgents(graph.sessions.accessToken().first)
                    } catch (ignored: IOException) {
                        AgentList.Failed("unreachable")
                    } catch (ignored: com.hypermind.jarvis.auth.EnrollmentLost) {
                        AgentList.Failed("signed_out")
                    }
                }
        }
        AgentsPanel(
            list = list,
            canRun = !busy && TaskTracker.terminal(snapshot),
            onRun = { agentId -> if (graph.taskTracker.runAgent(agentId, reminderDeliveryId = null)) onStarted() },
            onRefresh = {
                list = null
                scope.launch { version++ }
            },
        )
    }

    /**
     * "Remove this phone", after the user confirms it: revoke server-side (best
     * effort) and wipe everything here. The wipe flips [AppGraph.enrollment],
     * which takes the screen back to sign-in at once.
     */
    @Composable
    private fun RemovePhone(app: JarvisApplication) {
        val graph = app.graph
        val scope = rememberCoroutineScope()
        RemovePhoneButton {
            scope.launch {
                withContext(Dispatchers.IO) {
                    val device = graph.store.deviceId
                    try {
                        if (device != null) graph.api().revoke(device, graph.sessions.accessToken().first)
                    } catch (ignored: IOException) {
                        // Removed locally regardless; the server-side revoke can be done from another device.
                    } catch (ignored: com.hypermind.jarvis.auth.ApiException) {
                        // The server refused (e.g. already revoked): removed locally regardless.
                    } catch (ignored: com.hypermind.jarvis.auth.EnrollmentLost) {
                        // Already unusable server-side.
                    }
                }
                graph.connection.wanted = false
                ChannelService.stop(this@MainActivity)
                graph.forgetKey()
                notice.value = "This phone was removed."
                graph.revocation.wipe()
            }
        }
    }

    /** A web read waiting for the user, as the character's thought, on every tab. */
    @Composable
    private fun SiteQuestion(app: JarvisApplication) {
        val tracker = app.graph.taskTracker
        val presentation by app.graph.presentation.collectAsState()
        val snapshot by tracker.snapshot.collectAsState()
        val busy by tracker.busy.collectAsState()
        val asked = PanelContent.of(snapshot, presentation) as? PanelContent.Confirm ?: return
        val choice = ConfirmationText.siteChoice(asked.pending) ?: return
        val presence = stepUpPresence()
        ThoughtCloud(
            pending = asked.pending,
            choice = choice,
            busy = busy,
            answers =
                SiteAnswers(
                    everyTime = { tracker.approve(asked.taskId, asked.pending, presence = presence) },
                    once = { tracker.approve(asked.taskId, asked.pending, rememberSite = true, presence = presence) },
                    decline = { tracker.decline(asked.taskId, asked.pending) },
                ),
        )
    }

    private fun stepUpPresence() =
        BiometricPresence(
            this,
            title = getString(R.string.step_up_title),
            subtitle = getString(R.string.step_up_subtitle),
            cancel = getString(R.string.step_up_cancel),
        )

    /**
     * docs/23 §7: the status header and the task panel, both reading the app's
     * one presentation stream and the task tracker (the server's answers).
     * Every action goes to the tracker, i.e. to the server.
     */
    @Composable
    private fun TaskSurface(app: JarvisApplication) {
        val graph = app.graph
        val presentation by graph.presentation.collectAsState()
        val snapshot by graph.taskTracker.snapshot.collectAsState()
        val busy by graph.taskTracker.busy.collectAsState()
        // docs/27: where speech runs is the server's choice; asked again on each connect.
        val channelState by graph.channel.state.collectAsState()
        val connected = channelState is ChannelState.Connected
        var voiceView by remember { mutableStateOf(VoiceConfigView.DEFAULT) }
        LaunchedEffect(connected) {
            if (!connected) return@LaunchedEffect
            voiceView =
                withContext(Dispatchers.IO) {
                    try {
                        graph.api().voiceConfig(graph.sessions.accessToken().first)
                    } catch (ignored: IOException) {
                        VoiceConfigView.DEFAULT
                    } catch (ignored: com.hypermind.jarvis.auth.EnrollmentLost) {
                        VoiceConfigView.DEFAULT
                    }
                }
        }
        val heard = speech?.state?.collectAsState()
        // Read the server's answer aloud only if the user turned it on (off by default).
        val answer = (PanelContent.of(snapshot, presentation) as? PanelContent.Answer)?.text
        LaunchedEffect(answer) {
            if (answer != null && voiceView.tts == VoicePlacement.DEVICE) speaker?.speak(answer)
        }
        val presence = stepUpPresence()
        runOffer.value?.let { offer ->
            RunOfferCard(
                offer = offer,
                canRun = !busy && TaskTracker.terminal(snapshot),
                onRun = { if (graph.taskTracker.runAgent(offer.agentId, offer.deliveryId)) runOffer.value = null },
                onDismiss = { runOffer.value = null },
            )
        }
        TaskPanel(
            state = presentation,
            snapshot = snapshot,
            busy = busy,
            canSubmit = TaskTracker.terminal(snapshot),
            actions =
                TaskPanelActions(
                    submit = { text ->
                        graph.taskTracker.submit(text)
                        // Asking is local activity (it wakes a sleepy character); the request's
                        // words play no part in the expression (OD-CHAR-4).
                        app.character.onActivity()
                    },
                    approve = { taskId, pending -> graph.taskTracker.approve(taskId, pending, presence = presence) },
                    decline = { taskId, pending -> graph.taskTracker.decline(taskId, pending) },
                    cancel = { graph.taskTracker.cancel() },
                    retry = { graph.taskTracker.retry() },
                    dismiss = { graph.taskTracker.dismiss() },
                ),
            draft = draft.value,
            voice =
                heard?.value?.takeIf { voiceView.stt == VoicePlacement.DEVICE }?.let { current ->
                    VoiceControls(
                        state = current,
                        onListen = { listen() },
                        onStop = { speech?.stopListening() },
                    )
                },
        )
        if (voiceView.tts == VoicePlacement.DEVICE) SpeakResultsToggle(app)
    }

    /** Where a status's suggested action leads. Navigation only — none of it approves or grants anything. */
    private fun onUserAction(
        graph: AppGraph,
        action: PresentationText.UserAction,
    ) {
        when (action) {
            PresentationText.UserAction.CONNECT -> {
                graph.connection.wanted = true
                ChannelService.start(this)
            }
            PresentationText.UserAction.TRY_AGAIN -> graph.taskTracker.retry()
            PresentationText.UserAction.OPEN_SHIZUKU -> {
                // Running but JARVIS not allowed yet: Shizuku's own prompt. Otherwise open Shizuku.
                graph.requestShizukuPermission()
                UserActionIntents.of(this, action)?.let(::startActivity)
                    ?: run { notice.value = "Install and start Shizuku, then allow JARVIS in it." }
            }
            PresentationText.UserAction.OPEN_ACCESSIBILITY_SETTINGS,
            PresentationText.UserAction.OPEN_NOTIFICATION_ACCESS_SETTINGS,
            -> UserActionIntents.of(this, action)?.let(::startActivity)
            PresentationText.UserAction.SIGN_IN_AGAIN -> notice.value = "Sign in again to use this phone with JARVIS."
            PresentationText.UserAction.UPDATE_APP ->
                notice.value = "Install the JARVIS app version that matches your server."
            PresentationText.UserAction.OPEN_APP_TO_APPROVE -> Unit
        }
    }

    /**
     * docs/23 §4: waking this phone through Google Firebase when your server
     * needs it — offered only when the server has it configured, and off until
     * the user turns it on. A wake only reconnects; it never carries or runs
     * anything.
     */
    @Composable
    private fun PushToggle(app: JarvisApplication) {
        val graph = app.graph
        val scope = rememberCoroutineScope()
        var on by remember { mutableStateOf(graph.pushOptedIn) }
        var note by remember { mutableStateOf<String?>(null) }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Wake this phone when needed (Google Firebase)", style = MaterialTheme.typography.bodyMedium)
            Switch(checked = on, onCheckedChange = { wanted ->
                on = wanted
                scope.launch {
                    val status = withContext(Dispatchers.IO) { graph.setPushOptedIn(wanted) }
                    note =
                        when (status) {
                            is PushRegistrar.Status.Unavailable -> "Push is not available on this phone."
                            is PushRegistrar.Status.Pending -> "Not yet saved on your server; it will retry."
                            else -> null
                        }
                }
            })
        }
        note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    }

    /**
     * docs/23 §7: the floating status overlay — off until turned on here, and
     * shown only once the system's "display over other apps" is granted. It
     * shows state only and never approves anything.
     */
    @Composable
    private fun OverlayToggle(app: JarvisApplication) {
        val graph = app.graph
        val on by graph.overlaySettings.enabled.collectAsState()
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Floating status over other apps", style = MaterialTheme.typography.bodyMedium)
            Switch(checked = on, onCheckedChange = { wanted ->
                if (wanted && !OverlayController.canDraw(this@MainActivity)) {
                    startActivity(OverlayController.permissionIntent(this@MainActivity))
                }
                graph.overlaySettings.set(wanted)
            })
        }
    }

    @Composable
    private fun SpeakResultsToggle(app: JarvisApplication) {
        var on by remember { mutableStateOf(app.graph.voiceSettings.speakResults) }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Switch(checked = on, onCheckedChange = {
                on = it
                app.graph.voiceSettings.speakResults = it
                if (!it) speaker?.stop()
            })
            Text("Read results aloud", style = MaterialTheme.typography.bodyMedium)
        }
    }

    /** The per-app grid (PRD §13): local refusal at once, the server's grants reconciled after. */
    @Composable
    private fun Grid(app: JarvisApplication) {
        val graph = app.graph
        val scope = rememberCoroutineScope()
        var version by remember { mutableStateOf(0) }
        var status by remember { mutableStateOf<String?>(null) }
        val apps = remember { InstalledApps.launchable(this) }
        val grid = remember(version) { graph.grid.state() }

        fun after(result: GridSync.Result) {
            status =
                when (result) {
                    GridSync.Result.InSync -> null
                    is GridSync.Result.Pending -> "Not yet saved on your server; turned-off items are already off here."
                }
            version++
        }
        AppGrid(
            rows = GridRows.of(apps, grid, graph.appPolicy.current()),
            deviceState = grid.deviceState,
            status = status,
            onToggle = { pkg, toggle, on ->
                scope.launch { after(withContext(Dispatchers.IO) { graph.gridSync.set(pkg, toggle, on) }) }
            },
            onDeviceState = { on ->
                graph.grid.setDeviceState(on)
                version++
            },
        )
    }

    companion object {
        private val TABS = listOf("Tasks", "Agents", "This phone", "App permissions", "Settings")
        private const val TAB_TASKS = 0
        private const val TAB_AGENTS = 1
        private const val TAB_PHONE = 2
        private const val TAB_PERMISSIONS = 3
        const val EXTRA_NOTICE = "notice"
        const val EXTRA_REMINDER_DELIVERY = "reminder_delivery"
        const val EXTRA_REMINDER_RUN = "reminder_run"
        private const val MAX_DRAFT_CHARS = 8000
    }
}
