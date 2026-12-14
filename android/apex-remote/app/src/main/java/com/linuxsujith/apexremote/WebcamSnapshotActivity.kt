package com.linuxsujith.apexremote

import android.graphics.BitmapFactory
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityWebcamSnapshotBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.CameraStreamListener
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.network.RemoteEventListener
import com.linuxsujith.apexremote.storage.SecureConfigStore
import com.linuxsujith.apexremote.ui.NavChrome
import com.linuxsujith.apexremote.ui.NavTab
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

class WebcamSnapshotActivity : AppCompatActivity(), RemoteEventListener, CameraStreamListener {

    private lateinit var binding: ActivityWebcamSnapshotBinding
    private lateinit var client: ApexRemoteClient
    private lateinit var store: SecureConfigStore
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private var currentQuality = "medium"
    private var isStreaming = false
    private var isFullscreen = false
    private var frameCount = 0
    private var fpsWindowStart = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityWebcamSnapshotBinding.inflate(layoutInflater)
        setContentView(binding.root)

        client = ApexRemoteApp.client(this)
        store = SecureConfigStore(this)
        NavChrome.bindHeader(this, "CAMERA")
        NavChrome.bindBottomNav(this, NavTab.CAMERA)

        binding.btnTakeSnapshot.setOnClickListener { confirmAndStartLiveStream() }
        binding.btnCancelSnapshot.setOnClickListener { stopLiveCameraStream() }
        binding.btnCamFullscreen.setOnClickListener { toggleFullscreen() }

        binding.btnQualLow.setOnClickListener { selectQuality("low") }
        binding.btnQualMed.setOnClickListener { selectQuality("medium") }
        binding.btnQualHigh.setOnClickListener { selectQuality("high") }
        updateQualityButtons()
    }

    override fun onStart() {
        super.onStart()
        client.setListener(this)
        client.setCameraListener(this)
        if (store.isPaired()) client.startConnecting()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        refreshStatus()
    }

    override fun onStop() {
        if (isStreaming) {
            client.stopLiveCamera()
            isStreaming = false
        }
        client.setCameraListener(null)
        super.onStop()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun selectQuality(q: String) {
        currentQuality = q
        updateQualityButtons()
        if (isStreaming) {
            client.setLiveCameraQuality(q)
        }
    }

    private fun updateQualityButtons() {
        val activeBg = ContextCompat.getColor(this, R.color.apex_accent)
        val activeTxt = ContextCompat.getColor(this, R.color.apex_on_accent)
        val idleBg = ContextCompat.getColor(this, R.color.apex_surface_container_high)
        val idleTxt = ContextCompat.getColor(this, R.color.apex_on_surface)

        listOf(
            "low" to binding.btnQualLow,
            "medium" to binding.btnQualMed,
            "high" to binding.btnQualHigh
        ).forEach { (key, btn) ->
            val sel = key == currentQuality
            btn.backgroundTintList = android.content.res.ColorStateList.valueOf(if (sel) activeBg else idleBg)
            btn.setTextColor(if (sel) activeTxt else idleTxt)
        }
    }

    private fun toggleFullscreen() {
        isFullscreen = !isFullscreen
        val vis = if (isFullscreen) View.GONE else View.VISIBLE
        binding.camHeaderWrap.visibility = vis
        binding.camMetaCard.visibility = vis
        binding.camQualityRow.visibility = vis
        binding.camBottomNavWrap.visibility = vis

        val lp = binding.camViewportWrap.layoutParams
        lp.height = if (isFullscreen) ViewGroup.LayoutParams.MATCH_PARENT else (300 * resources.displayMetrics.density).toInt()
        binding.camViewportWrap.layoutParams = lp
    }

    private fun refreshStatus() {
        val cfg = store.loadConfig()
        if (cfg == null) {
            binding.tvCamLaptopName.text = "No Laptop Paired"
            binding.tvCamHardwareName.text = "Pair a laptop first"
            binding.tvWebcamStatus.text = "Pair your APEX laptop to view its live camera feed."
            return
        }
        binding.tvCamLaptopName.text = "${cfg.laptopName} · ${client.transportMode}"
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchWebcamStatus() }
            res.onSuccess { obj ->
                val avail = obj.optBoolean("available", false)
                val cams = obj.optJSONArray("cameras")
                val camName = cams?.optJSONObject(0)?.optString("name") ?: "No Camera"
                binding.tvCamHardwareName.text = if (avail) camName else "No camera hardware detected"
                binding.tvWebcamStatus.text = if (avail) {
                    "Ready (${client.transportMode}). Tap Start Live Camera to request authorization on ${cfg.laptopName}."
                } else {
                    "No camera device detected on ${cfg.laptopName}."
                }
            }.onFailure { err ->
                binding.tvCamHardwareName.text = "Laptop unreachable"
                binding.tvWebcamStatus.text = "Status check failed: ${err.message}"
            }
        }
    }

    private fun confirmAndStartLiveStream() {
        if (!store.isPaired()) {
            Toast.makeText(this, "Pair your APEX laptop first.", Toast.LENGTH_SHORT).show()
            return
        }
        if (client.connectionState != ConnectionState.CONNECTED) {
            Toast.makeText(this, "Waiting for live connection to laptop...", Toast.LENGTH_SHORT).show()
            client.reconnectNow()
            return
        }
        val laptop = store.loadConfig()?.laptopName ?: "your laptop"
        AlertDialog.Builder(this)
            .setTitle("Start Live Laptop Camera")
            .setMessage("Request live encrypted camera stream from $laptop? A visible CAMERA ACTIVE indicator will appear on the laptop.")
            .setPositiveButton("Start Stream") { _, _ -> authorizeAndStart() }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun authorizeAndStart() {
        binding.btnTakeSnapshot.isEnabled = false
        binding.tvWebcamStatus.text = "Requesting explicit authorization on laptop..."
        binding.tvCamLiveBadge.text = "AUTHORIZING"
        binding.tvCamLiveBadge.setBackgroundResource(R.drawable.bg_pill_warning)
        binding.tvCamLiveBadge.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))

        uiScope.launch {
            val authRes = withContext(Dispatchers.IO) { client.authorizeLiveCamera() }
            authRes.onSuccess { obj ->
                if (!obj.optBoolean("ok", false)) {
                    binding.btnTakeSnapshot.isEnabled = true
                    setIdleBadge("DENIED")
                    binding.tvWebcamStatus.text = obj.optString("error", "Camera authorization declined on laptop.")
                    return@onSuccess
                }
                fpsWindowStart = System.currentTimeMillis()
                frameCount = 0
                val sent = client.startLiveCamera(quality = currentQuality)
                if (!sent) {
                    binding.btnTakeSnapshot.isEnabled = true
                    setIdleBadge("OFFLINE")
                    binding.tvWebcamStatus.text = "WebSocket disconnected before stream could start."
                } else {
                    isStreaming = true
                    binding.tvWebcamStatus.text = "Starting live encrypted stream (${currentQuality})..."
                }
            }.onFailure { err ->
                binding.btnTakeSnapshot.isEnabled = true
                setIdleBadge("ERROR")
                binding.tvWebcamStatus.text = "Authorization failed: ${err.message}"
            }
        }
    }

    private fun stopLiveCameraStream() {
        isStreaming = false
        binding.btnTakeSnapshot.isEnabled = true
        client.stopLiveCamera()
        setIdleBadge("IDLE")
        binding.tvCamOverlayStats.text = "STOPPED"
        binding.tvWebcamStatus.text = "Camera stopped and hardware released."
    }

    private fun setIdleBadge(label: String) {
        binding.tvCamLiveBadge.text = label
        binding.tvCamLiveBadge.setBackgroundResource(R.drawable.bg_status_pill)
        binding.tvCamLiveBadge.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
    }

    override fun onCameraStatus(active: Boolean, cameraName: String, quality: String, message: String) {
        isStreaming = active
        binding.btnTakeSnapshot.isEnabled = !active
        binding.tvCamHardwareName.text = cameraName
        binding.tvCamStatTransport.text = client.transportMode
        if (active) {
            binding.camStandbyOverlay.visibility = View.GONE
            binding.tvCamLiveBadge.text = "LIVE"
            binding.tvCamLiveBadge.setBackgroundResource(R.drawable.bg_pill_green)
            binding.tvCamLiveBadge.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
            binding.tvWebcamStatus.text = "Streaming live from $cameraName ($quality · ${client.transportMode})"
        } else {
            binding.camStandbyOverlay.visibility = View.VISIBLE
            setIdleBadge("IDLE")
            binding.tvWebcamStatus.text = message
        }
    }

    override fun onCameraFrame(jpegBytes: ByteArray, width: Int, height: Int, cameraName: String, quality: String) {
        val bmp = BitmapFactory.decodeByteArray(jpegBytes, 0, jpegBytes.size) ?: return
        binding.camStandbyOverlay.visibility = View.GONE
        binding.ivWebcamSnapshot.setImageBitmap(bmp)
        binding.tvCamStatResolution.text = "${width}x${height}"
        binding.tvCamStatTransport.text = client.transportMode
        frameCount += 1
        val now = System.currentTimeMillis()
        val elapsed = now - fpsWindowStart
        if (elapsed >= 1000L) {
            val fps = (frameCount * 1000.0) / elapsed
            binding.tvCamStatFps.text = String.format("%.1f FPS", fps)
            binding.tvCamOverlayStats.text = String.format("CAMERA ACTIVE · %dx%d · %.1f FPS", width, height, fps)
            frameCount = 0
            fpsWindowStart = now
        }
        binding.tvCamLiveBadge.text = "LIVE"
        binding.tvCamLiveBadge.setBackgroundResource(R.drawable.bg_pill_green)
        binding.tvCamLiveBadge.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
    }

    override fun onCameraError(error: String) {
        isStreaming = false
        binding.btnTakeSnapshot.isEnabled = true
        binding.camStandbyOverlay.visibility = View.VISIBLE
        binding.tvCamStatFps.text = "0.0 FPS"
        binding.tvCamLiveBadge.text = "ERROR"
        binding.tvCamLiveBadge.setBackgroundResource(R.drawable.bg_pill_error)
        binding.tvCamLiveBadge.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
        binding.tvWebcamStatus.text = error
    }

    override fun onCameraStopped(reason: String) {
        isStreaming = false
        binding.btnTakeSnapshot.isEnabled = true
        binding.camStandbyOverlay.visibility = View.VISIBLE
        binding.tvCamStatResolution.text = "Standby"
        binding.tvCamStatFps.text = "0.0 FPS"
        setIdleBadge("IDLE")
        binding.tvCamOverlayStats.text = "STOPPED"
        binding.tvWebcamStatus.text = "Stream ended: $reason"
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) {
        NavChrome.updateHeaderConnection(this, state, detail)
        if (state == ConnectionState.RECONNECTING || state == ConnectionState.DISCONNECTED) {
            binding.tvCamOverlayStats.text = "RECONNECTING..."
        }
    }

    override fun onCommandStatus(commandId: String, status: String, message: String) = Unit
    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) = Unit
    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) = Unit
    override fun onHealthAlert(alert: JSONObject) = Unit
}
