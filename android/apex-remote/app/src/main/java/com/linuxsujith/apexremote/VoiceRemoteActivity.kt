package com.linuxsujith.apexremote

import android.Manifest
import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityVoiceRemoteBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.network.RemoteEventListener
import com.linuxsujith.apexremote.storage.SecureConfigStore
import com.linuxsujith.apexremote.ui.NavChrome
import com.linuxsujith.apexremote.ui.NavTab
import com.linuxsujith.apexremote.ui.VoiceHarmonicView
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

class VoiceRemoteActivity : AppCompatActivity(), RemoteEventListener {

    companion object {
        const val EXTRA_REPEAT_COMMAND = "extra_repeat_command"
        const val EXTRA_AUTO_LISTEN = "extra_auto_listen"
    }

    private lateinit var binding: ActivityVoiceRemoteBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient

    private var speechRecognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var isListening = false
    private var activeCommandId: String? = null
    private var lastCommandText: String = ""
    private var commandStartedMs: Long = 0L
    private var pulseAnim: ObjectAnimator? = null
    private lateinit var stateChips: Map<VoiceHarmonicView.VisualState, TextView>

    private val requestMicPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            beginVoiceCapture()
        } else {
            setPipelineState("ERROR", "Microphone permission denied", R.drawable.bg_pill_error, R.color.apex_error)
            Toast.makeText(this, "Microphone permission is needed for Voice Remote.", Toast.LENGTH_LONG).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityVoiceRemoteBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        stateChips = mapOf(
            VoiceHarmonicView.VisualState.READY to binding.chipStateReady,
            VoiceHarmonicView.VisualState.LISTENING to binding.chipStateListening,
            VoiceHarmonicView.VisualState.PROCESSING to binding.chipStateProcessing,
            VoiceHarmonicView.VisualState.EXECUTING to binding.chipStateExecuting,
            VoiceHarmonicView.VisualState.SPEAKING to binding.chipStateSpeaking,
            VoiceHarmonicView.VisualState.COMPLETED to binding.chipStateCompleted,
            VoiceHarmonicView.VisualState.FAILED to binding.chipStateFailed
        )

        NavChrome.bindHeader(this, "VOICE REMOTE")
        NavChrome.bindBottomNav(this, NavTab.VOICE)

        tts = TextToSpeech(this) { status ->
            ttsReady = status == TextToSpeech.SUCCESS
            if (ttsReady) {
                tts?.language = Locale.US
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        runOnUiThread {
                            setPipelineState("SPEAKING", "Reading response aloud...", R.drawable.bg_pill_green, R.color.apex_accent)
                        }
                    }

                    override fun onDone(utteranceId: String?) {
                        runOnUiThread {
                            setPipelineState("COMPLETED", "Executed on laptop", R.drawable.bg_pill_green, R.color.apex_success)
                            if (store.isVoiceAutoContinue() && !isFinishing && !isDestroyed && !isListening) {
                                toggleVoiceListening()
                            }
                        }
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = Unit
                })
            }
        }

        binding.btnMic.setOnClickListener { toggleVoiceListening() }
        binding.btnOpenHistory.setOnClickListener { startActivity(Intent(this, CommandHistoryActivity::class.java)) }
        binding.btnRepeatCommand.setOnClickListener {
            if (lastCommandText.isNotBlank()) dispatchCommandToLaptop(lastCommandText)
            else Toast.makeText(this, "No previous command yet.", Toast.LENGTH_SHORT).show()
        }
        binding.btnSpeakAnother.setOnClickListener {
            if (activeCommandId != null) {
                activeCommandId?.let { client.cancelCommand(it) }
                activeCommandId = null
                setPipelineState("READY", "Command cancelled", R.drawable.bg_pill_warning, R.color.apex_warning)
                updateActionButtons(executing = false)
            } else {
                toggleVoiceListening()
            }
        }
        binding.btnSendTyped.setOnClickListener { sendTypedInput() }
        binding.etCommandInput.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) {
                sendTypedInput()
                true
            } else false
        }

        binding.chipCmdChrome.setOnClickListener { dispatchCommandToLaptop("Open Chrome on my laptop") }
        binding.chipCmdGmail.setOnClickListener { dispatchCommandToLaptop("Open my Gmail account") }
        binding.chipCmdBattery.setOnClickListener { dispatchCommandToLaptop("Tell me my laptop battery") }
        binding.chipCmdCloseBrowser.setOnClickListener { dispatchCommandToLaptop("Close the browser") }

        handleIntentExtras(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntentExtras(intent)
    }

    private fun handleIntentExtras(intent: Intent?) {
        val repeatCmd = intent?.getStringExtra(EXTRA_REPEAT_COMMAND)?.trim().orEmpty()
        if (repeatCmd.isNotBlank()) {
            intent?.removeExtra(EXTRA_REPEAT_COMMAND)
            binding.root.post { dispatchCommandToLaptop(repeatCmd) }
            return
        }
        if (intent?.getBooleanExtra(EXTRA_AUTO_LISTEN, false) == true) {
            intent.removeExtra(EXTRA_AUTO_LISTEN)
            binding.root.post { toggleVoiceListening() }
        }
    }

    override fun onStart() {
        super.onStart()
        client.isAppInForeground = true
        client.setListener(this)
        if (store.isPaired()) client.startConnecting()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        NavChrome.bindBottomNav(this, NavTab.VOICE)
    }

    override fun onStop() {
        client.isAppInForeground = false
        stopVoiceCapture()
        super.onStop()
    }

    override fun onDestroy() {
        speechRecognizer?.destroy()
        speechRecognizer = null
        tts?.shutdown()
        tts = null
        stopPulse()
        super.onDestroy()
    }

    private fun sendTypedInput() {
        val txt = binding.etCommandInput.text.toString().trim()
        if (txt.isBlank()) return
        binding.etCommandInput.setText("")
        dispatchCommandToLaptop(txt)
    }

    private fun toggleVoiceListening() {
        if (isListening) {
            stopVoiceCapture()
            return
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestMicPerm.launch(Manifest.permission.RECORD_AUDIO)
            return
        }
        beginVoiceCapture()
    }

    private fun beginVoiceCapture() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            Toast.makeText(this, "Speech service unavailable. Use typed command below.", Toast.LENGTH_SHORT).show()
            return
        }
        speechRecognizer?.destroy()
        val sr = SpeechRecognizer.createSpeechRecognizer(this)
        speechRecognizer = sr
        sr.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                isListening = true
                setPipelineState("LISTENING", "Listening for command...", R.drawable.bg_pill_red, R.color.apex_accent)
                binding.tvMicHint.text = "Listening... tap mic to stop"
                binding.ivSpeakAnother.setImageResource(R.drawable.ic_close)
                binding.tvSpeakAnother.text = "Stop Listening"
                startPulse()
            }

            override fun onBeginningOfSpeech() {
                setPipelineState("SPEECH DETECTED", "Capturing speech...", R.drawable.bg_pill_warning, R.color.apex_warning)
            }

            override fun onRmsChanged(rmsdB: Float) = animateWaveForRms(rmsdB)
            override fun onBufferReceived(buffer: ByteArray?) = Unit

            override fun onEndOfSpeech() {
                setPipelineState("PROCESSING", "Recognizing speech...", R.drawable.bg_pill_warning, R.color.apex_warning)
            }

            override fun onError(error: Int) {
                isListening = false
                stopPulse()
                resetWaveBars()
                binding.tvMicHint.text = "Tap microphone to speak naturally to your laptop"
                binding.ivSpeakAnother.setImageResource(R.drawable.ic_mic)
                binding.tvSpeakAnother.text = "Speak Command"
                setPipelineState("READY", "No speech captured (code $error)", R.drawable.bg_status_pill, R.color.apex_on_surface_variant)
            }

            override fun onResults(results: Bundle?) {
                isListening = false
                stopPulse()
                resetWaveBars()
                binding.tvMicHint.text = "Tap microphone to speak naturally to your laptop"
                binding.ivSpeakAnother.setImageResource(R.drawable.ic_mic)
                binding.tvSpeakAnother.text = "Speak Command"
                val spoken = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                if (spoken.isNotBlank()) dispatchCommandToLaptop(spoken)
                else setPipelineState("READY", "No speech detected", R.drawable.bg_status_pill, R.color.apex_on_surface_variant)
            }

            override fun onPartialResults(partialResults: Bundle?) {
                val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                if (!partial.isNullOrBlank()) {
                    setPipelineState("SPEECH DETECTED", "Hearing speech...", R.drawable.bg_pill_warning, R.color.apex_warning)
                    binding.tvTranscript.text = "“$partial”"
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) = Unit
        })

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        }
        sr.startListening(intent)
    }

    private fun stopVoiceCapture() {
        if (isListening) {
            speechRecognizer?.stopListening()
            isListening = false
        }
        stopPulse()
        resetWaveBars()
        binding.tvMicHint.text = "Tap microphone to speak naturally to your laptop"
        binding.ivSpeakAnother.setImageResource(R.drawable.ic_mic)
        binding.tvSpeakAnother.text = "Speak Command"
    }

    private fun dispatchCommandToLaptop(text: String) {
        lastCommandText = text
        binding.tvTranscript.text = "“$text”"

        // Direct in-app camera navigation shortcut
        val low = text.lowercase(Locale.US)
        if (low.contains("show my laptop camera") || low.contains("open laptop camera") || low.contains("live camera")) {
            startActivity(Intent(this, WebcamSnapshotActivity::class.java))
            return
        }

        if (!store.isPaired()) {
            setPipelineState("FAILED", "Not paired", R.drawable.bg_pill_error, R.color.apex_error)
            binding.tvResponse.text = "No APEX laptop is paired. Open Settings -> Device Pairing first."
            return
        }
        if (client.connectionState != ConnectionState.CONNECTED) {
            setPipelineState("FAILED", "Laptop disconnected", R.drawable.bg_pill_error, R.color.apex_error)
            binding.tvResponse.text = "Laptop is currently offline. Reconnecting..."
            client.reconnectNow()
            return
        }

        val cmdId = "cmd_${UUID.randomUUID().toString().replace("-", "").take(16)}"
        commandStartedMs = System.currentTimeMillis()
        activeCommandId = cmdId
        setPipelineState("EXECUTING", "Executing on laptop...", R.drawable.bg_pill_warning, R.color.apex_warning)
        binding.tvElapsedTime.text = "..."
        binding.tvResponse.text = "Dispatched to laptop (${client.transportMode})..."
        updateActionButtons(executing = true)

        val (ok, resultOrErr) = client.sendVoiceCommand(text, cmdId)
        if (!ok) {
            activeCommandId = null
            setPipelineState("FAILED", "Delivery failed", R.drawable.bg_pill_error, R.color.apex_error)
            binding.tvResponse.text = resultOrErr
            updateActionButtons(executing = false)
        }
    }

    private fun updateActionButtons(executing: Boolean) {
        if (executing) {
            binding.ivSpeakAnother.setImageResource(R.drawable.ic_close)
            binding.tvSpeakAnother.text = "Cancel"
        } else {
            binding.ivSpeakAnother.setImageResource(R.drawable.ic_mic)
            binding.tvSpeakAnother.text = "Speak Command"
        }
    }

    private fun setPipelineState(badge: String, detail: String, bgRes: Int, colorRes: Int) {
        binding.pillStateReady.text = badge
        binding.pillStateReady.setBackgroundResource(bgRes)
        binding.pillStateReady.setTextColor(ContextCompat.getColor(this, colorRes))
        binding.tvExecStatus.text = detail

        val upper = badge.uppercase(Locale.US)
        val visual = when {
            upper.contains("LISTENING") -> VoiceHarmonicView.VisualState.LISTENING
            upper.contains("SPEECH") || upper.contains("PROCESS") -> VoiceHarmonicView.VisualState.PROCESSING
            upper.contains("SPEAKING") -> VoiceHarmonicView.VisualState.SPEAKING
            upper.contains("COMPLET") -> VoiceHarmonicView.VisualState.COMPLETED
            upper.contains("FAIL") || upper.contains("ERROR") -> VoiceHarmonicView.VisualState.FAILED
            upper.contains("EXECUT") || upper.contains("RUN") || upper.contains("QUEUE") || upper.contains("THINK") ->
                VoiceHarmonicView.VisualState.EXECUTING
            else -> VoiceHarmonicView.VisualState.READY
        }
        binding.voiceHarmonicView.visualState = visual
        if (::stateChips.isInitialized) {
            stateChips.forEach { (st, chip) ->
                val active = st == visual
                chip.setBackgroundResource(if (active) R.drawable.bg_btn_primary else R.drawable.bg_status_pill)
                chip.setTextColor(
                    ContextCompat.getColor(
                        this,
                        when {
                            active -> R.color.apex_on_accent
                            st == VoiceHarmonicView.VisualState.FAILED -> R.color.apex_error
                            else -> R.color.apex_on_surface_variant
                        }
                    )
                )
            }
        }
    }

    private fun animateWaveForRms(rmsdB: Float) {
        val norm = ((rmsdB.coerceIn(-2f, 12f) + 2f) / 14f)
        binding.voiceHarmonicView.rmsLevel = norm
    }

    private fun resetWaveBars() {
        binding.voiceHarmonicView.rmsLevel = 0f
    }

    private fun startPulse() {
        pulseAnim?.cancel()
        pulseAnim = ObjectAnimator.ofFloat(binding.micPulseView, "alpha", 0.25f, 1f).apply {
            duration = 550L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            start()
        }
    }

    private fun stopPulse() {
        pulseAnim?.cancel()
        binding.micPulseView.alpha = 0.7f
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) {
        NavChrome.updateHeaderConnection(this, state, detail)
    }

    override fun onCommandStatus(commandId: String, status: String, message: String) {
        if (commandId == activeCommandId) {
            val label = when (status.lowercase(Locale.US)) {
                "received", "thinking", "understanding" -> "PROCESSING"
                "executing" -> "EXECUTING"
                else -> status.uppercase(Locale.US)
            }
            setPipelineState(label, message, R.drawable.bg_pill_warning, R.color.apex_warning)
        }
    }

    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) {
        if (commandId == activeCommandId) {
            activeCommandId = null
            updateActionButtons(executing = false)
            val elapsedMs = if (commandStartedMs > 0L) System.currentTimeMillis() - commandStartedMs else 0L
            binding.tvElapsedTime.text = String.format(Locale.US, "%.2fs", elapsedMs / 1000.0)
            if (ok) {
                setPipelineState("COMPLETED", "Executed on laptop", R.drawable.bg_pill_green, R.color.apex_success)
                val out = responseText.ifBlank { "Done." }
                binding.tvResponse.text = out
                if (ttsReady && store.isTtsEnabled()) {
                    tts?.speak(out.take(260), TextToSpeech.QUEUE_FLUSH, null, commandId)
                }
            } else {
                setPipelineState("FAILED", status.replaceFirstChar { it.uppercase() }, R.drawable.bg_pill_error, R.color.apex_error)
                binding.tvResponse.text = errorText ?: responseText.ifBlank { "Command failed on laptop." }
            }
        }
    }

    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) {
        AlertDialog.Builder(this)
            .setTitle("Confirm Laptop Action (Level $level)")
            .setMessage(message)
            .setCancelable(false)
            .setPositiveButton("Approve") { _, _ -> client.sendConfirmationDecision(confirmId, true) }
            .setNegativeButton("Decline") { _, _ -> client.sendConfirmationDecision(confirmId, false) }
            .show()
    }

    override fun onHealthAlert(alert: JSONObject) {
        NavChrome.bindBottomNav(this, NavTab.VOICE)
    }
}
