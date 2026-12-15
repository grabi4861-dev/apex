package com.linuxsujith.apexremote.network

import android.content.Context
import com.linuxsujith.apexremote.storage.PairedLaptopConfig
import com.linuxsujith.apexremote.storage.SecureConfigStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

enum class ConnectionState {
    NOT_PAIRED,
    SEARCHING,
    QR_SCANNING,
    PAIRING,
    WAITING_FOR_APPROVAL,
    CONNECTING,
    CONNECTED,
    DISCONNECTED,
    RECONNECTING,
    CONNECTION_FAILED,
    DEVICE_UNAVAILABLE
}

interface RemoteEventListener {
    fun onConnectionStateChanged(state: ConnectionState, detail: String)
    fun onCommandStatus(commandId: String, status: String, message: String)
    fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?)
    fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String)
    fun onHealthAlert(alert: JSONObject)
}

interface CameraStreamListener {
    fun onCameraStatus(active: Boolean, cameraName: String, quality: String, message: String)
    fun onCameraFrame(jpegBytes: ByteArray, width: Int, height: Int, cameraName: String, quality: String)
    fun onCameraError(error: String)
    fun onCameraStopped(reason: String)
}

class ApexRemoteClient(private val context: Context) {
    private val store = SecureConfigStore(context)
    private val discovery = NetworkDiscovery(context)
    private val manager = ConnectionManager(context, store, discovery)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    var isAppInForeground: Boolean
        get() = manager.isAppInForeground
        set(value) { manager.isAppInForeground = value }

    val transportMode: String
        get() = manager.transportMode

    val connectionState: ConnectionState
        get() = manager.connectionState

    val connectionDetail: String
        get() = manager.connectionDetail

    val lastDiagnostic: DiagnosticReport?
        get() = manager.lastDiagnostic

    fun setListener(l: RemoteEventListener?) {
        manager.listener = l
    }

    fun setCameraListener(l: CameraStreamListener?) {
        manager.cameraListener = l
    }

    fun resetClient() = manager.resetClient()

    fun pairWithQrJson(
        qrJson: String,
        onProgress: ((String) -> Unit)? = null
    ): Result<PairedLaptopConfig> = manager.pairWithQrJson(qrJson, onProgress)

    fun pairWithShortCode(
        shortCodeInput: String,
        manualHost: String = "",
        manualPort: Int = 8765,
        manualRelayUrl: String = "",
        onProgress: ((String) -> Unit)? = null
    ): Result<PairedLaptopConfig> =
        manager.pairWithShortCode(shortCodeInput, manualHost, manualPort, manualRelayUrl, onProgress)

    fun discoverAnyLaptopOnLan(): DiscoveredLaptop? =
        discovery.discoverLaptopsOnLan().firstOrNull()

    fun discoverAllLaptopsOnLan(): List<DiscoveredLaptop> =
        discovery.discoverLaptopsOnLan()

    fun networkStatusLabel(): String = discovery.describeNetworkStatus()

    fun hasActiveNetwork(): Boolean = discovery.hasActiveNetwork()

    fun setTransientState(state: ConnectionState, detail: String) =
        manager.setTransientState(state, detail)

    fun discoverLaptopOnLan(expectedLaptopId: String, expectedCertSha256: String, expectedSpkiSha256: String = ""): Boolean =
        manager.discoverLaptopOnLan(expectedLaptopId, expectedCertSha256, expectedSpkiSha256)

    fun diagnoseCurrentConnection(): DiagnosticReport = manager.diagnoseCurrentConnection()

    fun startConnecting() = manager.startConnecting()

    fun stopConnecting() = manager.stopConnecting()

    fun reconnectNow() = manager.reconnectNow()

    fun sendVoiceCommand(
        text: String,
        commandId: String = "cmd_${UUID.randomUUID().toString().replace("-", "").take(16)}"
    ): Pair<Boolean, String> {
        store.loadConfig() ?: return false to "Phone is not paired with an APEX laptop."
        if (manager.connectionState != ConnectionState.CONNECTED) {
            return false to "Laptop is disconnected. Command was not executed."
        }
        val clean = text.trim()
        manager.pendingCommandTexts[commandId] = clean to System.currentTimeMillis()
        val payload = JSONObject()
            .put("type", "command")
            .put("command_id", commandId)
            .put("text", clean)
        val sent = manager.sendWsFrame(payload)
        return if (sent) {
            true to commandId
        } else {
            manager.pendingCommandTexts.remove(commandId)
            false to "Failed to send command — laptop connection lost."
        }
    }

    fun sendConfirmationDecision(confirmId: String, approved: Boolean) {
        manager.sendWsFrame(
            JSONObject()
                .put("type", "confirm_response")
                .put("confirm_id", confirmId)
                .put("approved", approved)
        )
    }

    fun cancelCommand(commandId: String) {
        manager.sendWsFrame(
            JSONObject()
                .put("type", "cancel_command")
                .put("command_id", commandId)
        )
    }

    // --- Live Camera Streaming Controls ---
    fun authorizeLiveCamera(cameraDevice: String? = null): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val body = JSONObject().apply {
            if (!cameraDevice.isNullOrBlank()) put("device", cameraDevice)
        }
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/webcam/authorize", body)
    }

    fun startLiveCamera(quality: String = "medium", cameraDevice: String? = null): Boolean {
        val frame = JSONObject()
            .put("type", "camera_start")
            .put("quality", quality)
            .apply { if (!cameraDevice.isNullOrBlank()) put("camera_device", cameraDevice) }
        return manager.sendWsFrame(frame)
    }

    fun setLiveCameraQuality(quality: String): Boolean =
        manager.sendWsFrame(JSONObject().put("type", "camera_quality").put("quality", quality))

    fun stopLiveCamera() {
        manager.sendWsFrame(JSONObject().put("type", "camera_stop"))
        scope.launch {
            runCatching {
                val cfg = store.loadConfig() ?: return@runCatching
                manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/webcam/stop", JSONObject())
            }
        }
    }

    fun fetchHealthReport(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val obj = manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/health")
        if (!obj.optBoolean("ok", false)) error(obj.optString("error", "Health unavailable"))
        val health = obj.getJSONObject("health")
        store.saveDistro(health.optString("distro", ""))
        val nowStr = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
        store.saveLastHealth(health, nowStr)
        health
    }

    fun fetchStatusSummary(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/status")
    }

    fun fetchDiagnostics(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/diagnostics")
    }

    fun fetchCommands(): Result<JSONArray> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val obj = manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/commands")
        val arr = obj.optJSONArray("commands") ?: JSONArray()
        store.mergeServerCommands(arr)
        arr
    }

    fun fetchAllAlerts(): Result<JSONArray> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val obj = manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/alerts")
        val arr = obj.optJSONArray("alerts") ?: JSONArray()
        store.mergeServerAlerts(arr)
        arr
    }

    fun markAlertsReadOnServer(ids: List<String>? = null): Result<Int> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val body = JSONObject().apply { if (ids != null) put("alert_ids", JSONArray(ids)) }
        val obj = manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/alerts/mark_read", body)
        if (ids == null) store.markAlertRead(null) else ids.forEach { store.markAlertRead(it) }
        obj.optInt("marked_read", 0)
    }

    fun clearAlertsOnServer(ids: List<String>? = null): Result<Int> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val body = JSONObject().apply { if (ids != null) put("alert_ids", JSONArray(ids)) }
        val obj = manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/alerts/clear", body)
        if (ids == null) store.removeAlert(null) else ids.forEach { store.removeAlert(it) }
        obj.optInt("cleared", 0)
    }

    fun sendTestAlert(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val body = JSONObject().put("message", "Diagnostic notification verified from APEX Remote.")
        val obj = manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/alerts/test", body)
        val alert = obj.getJSONObject("alert")
        com.linuxsujith.apexremote.notifications.NotificationHelper.showHealthAlert(context, store, alert)
        alert
    }

    fun fetchFcmStatus(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/fcm/status")
    }

    fun fetchPendingAlertsAndAck(): List<JSONObject> {
        val cfg = store.loadConfig() ?: return emptyList()
        val alerts = mutableListOf<JSONObject>()
        runCatching {
            val obj = manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/alerts?pending_only=1")
            val arr = obj.optJSONArray("alerts") ?: return@runCatching
            val ids = JSONArray()
            for (i in 0 until arr.length()) {
                val a = arr.optJSONObject(i) ?: continue
                alerts.add(a)
                val aid = a.optString("alert_id", "")
                if (aid.isNotBlank()) ids.put(aid)
            }
            if (ids.length() > 0) {
                manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/alerts/ack", JSONObject().put("alert_ids", ids))
            }
        }.onFailure {
            discoverLaptopOnLan(cfg.laptopId, cfg.certSha256, cfg.spkiSha256)
        }
        return alerts
    }

    fun fetchPreferences(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/settings").getJSONObject("preferences")
    }

    fun updatePreferences(updates: JSONObject): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/settings", updates)
    }

    fun unpairLaptop(): Boolean {
        val cfg = store.loadConfig()
        if (cfg != null) {
            runCatching { manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/unpair", JSONObject()) }
        }
        stopLiveCamera()
        stopConnecting()
        store.clearPairing()
        manager.resetClient()
        return true
    }

    fun execRemoteTerminal(
        command: String,
        cwd: String = "",
        confirmed: Boolean = false,
        biometricVerified: Boolean = false,
        execId: String = ""
    ): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val body = JSONObject()
            .put("command", command)
            .put("cwd", cwd)
            .put("confirmed", confirmed)
            .put("biometric_verified", biometricVerified)
            .apply { if (execId.isNotBlank()) put("exec_id", execId) }
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/terminal/exec", body)
    }

    fun cancelRemoteTerminal(execId: String): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/terminal/cancel", JSONObject().put("exec_id", execId))
    }

    fun fetchTerminalHistory(): Result<JSONArray> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/terminal/history").optJSONArray("history") ?: JSONArray()
    }

    fun fetchMacros(): Result<JSONArray> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/macros").optJSONArray("macros") ?: JSONArray()
    }

    fun executeMacro(macroId: String, confirmed: Boolean = false): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(
            cfg, "POST", "/api/v1/macros/execute",
            JSONObject().put("macro_id", macroId).put("confirmed", confirmed)
        )
    }

    fun createMacro(
        title: String,
        actionKind: String,
        actionTarget: String,
        requiresConfirmation: Boolean
    ): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(
            cfg, "POST", "/api/v1/macros/create",
            JSONObject()
                .put("title", title)
                .put("action_kind", actionKind)
                .put("action_target", actionTarget)
                .put("requires_confirmation", requiresConfirmation)
        )
    }

    fun deleteMacro(macroId: String): Result<Boolean> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/macros/delete", JSONObject().put("macro_id", macroId))
            .optBoolean("ok", false)
    }

    fun uploadScannedDocument(
        filename: String,
        folder: String,
        format: String,
        imageBase64: String,
        ocrText: String
    ): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(
            cfg, "POST", "/api/v1/scanner/upload",
            JSONObject()
                .put("filename", filename)
                .put("folder", folder)
                .put("format", format)
                .put("image_base64", imageBase64)
                .put("ocr_text", ocrText)
        )
    }

    fun fetchWebcamStatus(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/webcam/status")
    }

    fun requestWebcamSnapshot(confirmed: Boolean): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/webcam/snapshot", JSONObject().put("confirmed", confirmed))
    }

    fun cancelWebcamSnapshot(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(cfg, "POST", "/api/v1/webcam/cancel", JSONObject())
    }

    fun fetchWolInfo(): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        val obj = manager.executeAuthenticatedApi(cfg, "GET", "/api/v1/power/wol-info")
        val prim = obj.optJSONObject("primary")
        if (prim != null) {
            store.saveWolInfo(
                mac = prim.optString("mac", ""),
                broadcastIp = prim.optString("broadcast", "255.255.255.255"),
                supported = obj.optBoolean("supported", false),
                enabled = obj.optBoolean("enabled", false),
                note = obj.optString("note", "")
            )
        }
        obj
    }

    fun sendWakeOnLanMagicPacket(macAddress: String, broadcastIp: String = "255.255.255.255"): Result<String> = runCatching {
        val hex = macAddress.replace(Regex("[^0-9A-Fa-f]"), "")
        if (hex.length != 12) error("Invalid MAC address: $macAddress")
        val macBytes = ByteArray(6) { idx -> hex.substring(idx * 2, idx * 2 + 2).toInt(16).toByte() }
        val packet = ByteArray(102)
        for (i in 0 until 6) packet[i] = 0xFF.toByte()
        for (i in 0 until 16) System.arraycopy(macBytes, 0, packet, 6 + i * 6, 6)
        val targetIp = broadcastIp.ifBlank { "255.255.255.255" }
        DatagramSocket().use { sock ->
            sock.broadcast = true
            sock.send(DatagramPacket(packet, packet.size, InetAddress.getByName(targetIp), 9))
        }
        "Sent 102-byte Wake-on-LAN Magic Packet to $macAddress via $targetIp:9"
    }

    fun sendPowerAction(
        action: String,
        targetLaptopId: String,
        confirmed: Boolean,
        biometricVerified: Boolean
    ): Result<JSONObject> = runCatching {
        val cfg = store.loadConfig() ?: error("Not paired")
        manager.executeAuthenticatedApi(
            cfg, "POST", "/api/v1/power/action",
            JSONObject()
                .put("action", action)
                .put("target_laptop_id", targetLaptopId)
                .put("confirmed", confirmed)
                .put("biometric_verified", biometricVerified)
        )
    }
}
