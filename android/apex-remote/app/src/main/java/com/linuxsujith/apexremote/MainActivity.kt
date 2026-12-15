package com.linuxsujith.apexremote

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.SeekBar
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityMainBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.network.RemoteEventListener
import com.linuxsujith.apexremote.notifications.HealthSyncWorker
import com.linuxsujith.apexremote.notifications.NotificationHelper
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.storage.SecureConfigStore
import com.linuxsujith.apexremote.ui.ApexOrbView
import com.linuxsujith.apexremote.ui.NavChrome
import com.linuxsujith.apexremote.ui.NavTab
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.Locale
import java.util.UUID

class MainActivity : AppCompatActivity(), RemoteEventListener {

    private lateinit var binding: ActivityMainBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var activeCmdId: String? = null

    private val requestNotifPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { _ -> refreshBannerPrompt() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        store = SecureConfigStore(this)
        val app = ApexRemoteApp.app(this)
        if (store.isBiometricRequired() && !app.isSessionUnlocked &&
            BiometricAuthHelper.canAuthenticate(this, allowDeviceCredential = store.isDeviceCredentialFallbackAllowed())
        ) {
            startActivity(Intent(this, BiometricLockActivity::class.java))
            finish()
            return
        }

        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        client = ApexRemoteApp.client(this)

        NavChrome.bindHeader(this, "HOME")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        binding.tvDashRefresh.setOnClickListener { syncTelemetry() }
        binding.cardVoiceHero.setOnClickListener {
            startActivity(Intent(this, VoiceRemoteActivity::class.java).putExtra(VoiceRemoteActivity.EXTRA_AUTO_LISTEN, true))
        }
        binding.btnDashSendCmd.setOnClickListener { sendQuickCommand(binding.etDashQuickCmd.text.toString(), clearInput = true) }
        binding.etDashQuickCmd.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) {
                sendQuickCommand(binding.etDashQuickCmd.text.toString(), clearInput = true)
                true
            } else false
        }

        // Quick Actions connected to real workstation actions & power endpoints
        binding.qaLock.setOnClickListener { executePowerQuickAction("lock", "Lock Laptop", requireBioPrompt = false) }
        binding.qaSleep.setOnClickListener { executePowerQuickAction("suspend", "Put Laptop to Sleep", requireBioPrompt = true) }
        binding.qaBrowser.setOnClickListener { sendQuickCommand("open browser", clearInput = false) }
        binding.qaFiles.setOnClickListener { sendQuickCommand("open file manager", clearInput = false) }
        binding.qaDesktop.setOnClickListener { startActivity(Intent(this, LaptopHealthActivity::class.java)) }
        binding.qaRestart.setOnClickListener { executePowerQuickAction("restart", "Restart Laptop", requireBioPrompt = true) }
        binding.qaShutdown.setOnClickListener { executePowerQuickAction("shutdown", "Shut Down Laptop", requireBioPrompt = true) }

        binding.seekDashVolume.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                binding.tvDashVolumePct.text = "$progress%"
            }

            override fun onStartTrackingTouch(seekBar: SeekBar?) = Unit

            override fun onStopTrackingTouch(seekBar: SeekBar?) {
                val pct = seekBar?.progress ?: return
                sendQuickCommand("set volume to $pct percent", clearInput = false)
            }
        })

        // Workstation module shortcuts
        binding.btnDashLiveCamera.setOnClickListener { startActivity(Intent(this, WebcamSnapshotActivity::class.java)) }
        binding.btnDashLaptopHealth.setOnClickListener { startActivity(Intent(this, LaptopHealthActivity::class.java)) }
        binding.btnDashMacros.setOnClickListener { startActivity(Intent(this, QuickMacrosActivity::class.java)) }
        binding.btnDashTerminal.setOnClickListener { startActivity(Intent(this, RemoteTerminalActivity::class.java)) }
        binding.btnDashScanner.setOnClickListener { startActivity(Intent(this, DocumentScannerActivity::class.java)) }
        binding.btnDashPower.setOnClickListener { startActivity(Intent(this, PowerControlActivity::class.java)) }
        binding.btnDashManageDevice.setOnClickListener { startActivity(Intent(this, LaptopPairingActivity::class.java)) }
        binding.btnDashCmdHistory.setOnClickListener { startActivity(Intent(this, CommandHistoryActivity::class.java)) }

        refreshBannerPrompt()
    }

    override fun onStart() {
        super.onStart()
        client.isAppInForeground = true
        client.setListener(this)
        if (store.isPaired()) {
            client.startConnecting()
            HealthSyncWorker.syncNow(this)
        }
        updateHeroStatus(client.connectionState)
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        NavChrome.bindBottomNav(this, NavTab.HOME)
        refreshBannerPrompt()
        renderCachedOrEmptyTelemetry()
        syncTelemetry()
    }

    override fun onStop() {
        client.isAppInForeground = false
        super.onStop()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun updateHeroStatus(state: ConnectionState) {
        val cfg = store.loadConfig()
        val host = cfg?.laptopName?.ifBlank { "Workstation" } ?: "Workstation"
        when (state) {
            ConnectionState.CONNECTED -> {
                binding.apexOrbView.isConnected = true
                binding.apexOrbView.isConnecting = false
                binding.tvHeroTitle.text = "APEX IS READY"
                binding.tvHeroLaptopPill.text = "$host · Connected"
                binding.tvHeroLaptopPill.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
                binding.tvHeroTransportPill.text = client.transportMode
            }
            ConnectionState.SEARCHING,
            ConnectionState.QR_SCANNING,
            ConnectionState.PAIRING,
            ConnectionState.WAITING_FOR_APPROVAL,
            ConnectionState.CONNECTING,
            ConnectionState.RECONNECTING -> {
                binding.apexOrbView.isConnected = false
                binding.apexOrbView.isConnecting = true
                binding.tvHeroTitle.text = when (state) {
                    ConnectionState.WAITING_FOR_APPROVAL -> "APPROVE ON LAPTOP"
                    ConnectionState.SEARCHING -> "SEARCHING DEVICES"
                    ConnectionState.PAIRING -> "PAIRING WORKSTATION"
                    ConnectionState.RECONNECTING -> "RECONNECTING LINK"
                    else -> "CONNECTING LINK"
                }
                binding.tvHeroLaptopPill.text = "$host · Linking"
                binding.tvHeroLaptopPill.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
                binding.tvHeroTransportPill.text = client.transportMode.ifBlank { "TLS Handshake" }
            }
            ConnectionState.DISCONNECTED,
            ConnectionState.CONNECTION_FAILED,
            ConnectionState.DEVICE_UNAVAILABLE -> {
                binding.apexOrbView.isConnected = false
                binding.apexOrbView.isConnecting = false
                binding.tvHeroTitle.text = when (state) {
                    ConnectionState.CONNECTION_FAILED -> "CONNECTION FAILED"
                    ConnectionState.DEVICE_UNAVAILABLE -> "DEVICE UNAVAILABLE"
                    else -> "LAPTOP OFFLINE"
                }
                binding.tvHeroLaptopPill.text = if (state == ConnectionState.DEVICE_UNAVAILABLE) "$host · Unavailable" else "$host · Offline"
                binding.tvHeroLaptopPill.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
                binding.tvHeroTransportPill.text = "Awaiting Link"
            }
            ConnectionState.NOT_PAIRED -> {
                binding.apexOrbView.isConnected = false
                binding.apexOrbView.isConnecting = false
                binding.tvHeroTitle.text = "PAIR A WORKSTATION"
                binding.tvHeroLaptopPill.text = "Not Paired"
                binding.tvHeroLaptopPill.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
                binding.tvHeroTransportPill.text = "Standby"
            }
        }
    }

    private fun executePowerQuickAction(action: String, title: String, requireBioPrompt: Boolean) {
        val cfg = store.loadConfig()
        if (cfg == null) {
            Toast.makeText(this, "Pair your laptop first to run power actions.", Toast.LENGTH_SHORT).show()
            return
        }
        val runDispatch = { bioVerified: Boolean ->
            AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage("Execute remote '$action' on ${cfg.laptopName}?")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Execute") { _, _ ->
                    binding.tvDashLastResult.text = "Dispatching $action to ${cfg.laptopName}..."
                    uiScope.launch {
                        val res = withContext(Dispatchers.IO) {
                            client.sendPowerAction(
                                action = action,
                                targetLaptopId = cfg.laptopId,
                                confirmed = true,
                                biometricVerified = bioVerified
                            )
                        }
                        res.onSuccess { obj ->
                            val msg = obj.optString("message", obj.optString("error", "$action executed."))
                            binding.tvDashLastResult.text = msg
                            Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                        }.onFailure { err ->
                            val msg = err.message ?: "Power action failed."
                            binding.tvDashLastResult.text = msg
                            Toast.makeText(this@MainActivity, msg, Toast.LENGTH_LONG).show()
                        }
                    }
                }
                .show()
        }

        val mustPrompt = (requireBioPrompt || store.isPowerConfirmRequired()) &&
            store.isBiometricRequired() &&
            BiometricAuthHelper.canAuthenticate(this, allowDeviceCredential = store.isDeviceCredentialFallbackAllowed())

        if (mustPrompt) {
            BiometricAuthHelper.authenticate(
                activity = this,
                title = title,
                subtitle = "Confirm identity before executing '$action' on ${cfg.laptopName}",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = { runDispatch(true) },
                onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
            )
        } else {
            val sessionAuth = ApexRemoteApp.app(this).isSessionUnlocked
            if (!sessionAuth && store.isBiometricRequired()) {
                Toast.makeText(this, "Biometric verification required.", Toast.LENGTH_SHORT).show()
            } else {
                runDispatch(sessionAuth)
            }
        }
    }

    private fun refreshBannerPrompt() {
        if (!store.isPaired()) {
            binding.bannerPrompt.visibility = View.VISIBLE
            binding.tvBannerPrompt.text = "No laptop paired. Scan your laptop QR code or enter the pairing code."
            binding.btnBannerAction.text = "Pair Now"
            binding.btnBannerAction.setOnClickListener {
                startActivity(Intent(this, LaptopPairingActivity::class.java))
            }
        } else if (!NotificationHelper.hasNotificationPermission(this) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            binding.bannerPrompt.visibility = View.VISIBLE
            binding.tvBannerPrompt.text = "Allow notifications to receive battery, thermal, and system alerts."
            binding.btnBannerAction.text = "Allow"
            binding.btnBannerAction.setOnClickListener {
                requestNotifPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        } else {
            binding.bannerPrompt.visibility = View.GONE
        }
    }

    private fun renderCachedOrEmptyTelemetry() {
        val cfg = store.loadConfig()
        if (cfg == null) {
            binding.tvDashLaptopName.text = "No Laptop Connected"
            binding.tvDashOsAndSync.text = "Pair your APEX laptop to view real telemetry"
            binding.tvDashBattery.text = "--"
            binding.tvDashCpu.text = "--"
            binding.tvDashRam.text = "--"
            binding.tvDashStorage.text = "--"
            binding.tvDashTemp.text = "--"
            binding.tvDashCamera.text = "Unavailable"
            return
        }
        binding.tvDashLaptopName.text = cfg.laptopName
        val cached = store.getLastHealth()
        val syncAt = store.getLastSyncAt()
        if (cached != null) {
            bindHealthTelemetry(cached, syncAt, cameraActive = false)
        } else {
            binding.tvDashOsAndSync.text = "Connecting (${client.transportMode})..."
        }
    }

    private fun syncTelemetry() {
        val cfg = store.loadConfig() ?: return
        binding.tvDashRefresh.text = "..."
        uiScope.launch {
            val statusRes = withContext(Dispatchers.IO) { client.fetchStatusSummary() }
            binding.tvDashRefresh.text = "Sync"
            statusRes.onSuccess { st ->
                val health = st.optJSONObject("health")
                val camActive = st.optBoolean("camera_active", false)
                if (health != null) {
                    val distro = health.optString("distro", "")
                    if (distro.isNotBlank()) store.saveDistro(distro)
                    val nowLabel = java.text.SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(java.util.Date())
                    val fullLabel = java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(java.util.Date())
                    store.saveLastHealth(health, nowLabel)
                    store.saveLastConnectedAt(fullLabel)
                    bindHealthTelemetry(health, nowLabel, camActive)
                }
            }.onFailure {
                val hRes = withContext(Dispatchers.IO) { client.fetchHealthReport() }
                hRes.onSuccess { health ->
                    bindHealthTelemetry(health, store.getLastSyncAt(), false)
                }.onFailure { err ->
                    binding.tvDashOsAndSync.text = "${cfg.laptopName} · Offline (${err.message ?: "unreachable"})"
                }
            }
        }
    }

    private fun bindHealthTelemetry(h: JSONObject, syncTime: String, cameraActive: Boolean) {
        val cfg = store.loadConfig()
        val host = h.optString("hostname", cfg?.laptopName ?: "APEX Laptop")
        val distro = h.optString("distro", store.getDistro().ifBlank { "Desktop" })
        binding.tvDashLaptopName.text = host
        binding.tvDashOsAndSync.text = "$distro · ${client.transportMode}" + if (syncTime.isNotBlank()) " · Synced $syncTime" else ""

        val bat = h.optJSONObject("battery")
        binding.tvDashBattery.text = if (bat != null && bat.optBoolean("available", false)) {
            val pct = bat.optDouble("percent", 0.0).toInt()
            val plugged = bat.optBoolean("power_plugged", false)
            if (plugged) "$pct% AC" else "$pct%"
        } else "N/A"

        val cpu = h.optJSONObject("cpu")
        binding.tvDashCpu.text = if (cpu != null) "${cpu.optDouble("percent", 0.0).toInt()}%" else "--"

        val mem = h.optJSONObject("memory")
        binding.tvDashRam.text = if (mem != null) "${mem.optDouble("percent", 0.0).toInt()}%" else "--"

        val disks = h.optJSONArray("storage")
        val rootDisk = disks?.optJSONObject(0)
        binding.tvDashStorage.text = if (rootDisk != null) {
            "${rootDisk.optDouble("free_gb", 0.0).toInt()} GB free"
        } else "--"

        val temp = h.optJSONObject("temperature")
        binding.tvDashTemp.text = if (temp != null && temp.optBoolean("available", false) && !temp.isNull("max_cpu_c")) {
            "${temp.optDouble("max_cpu_c", 0.0).toInt()}°C"
        } else "N/A"

        binding.tvDashCamera.text = if (cameraActive) "ACTIVE" else "Idle"
        binding.tvDashCamera.setTextColor(
            ContextCompat.getColor(this, if (cameraActive) R.color.apex_success else R.color.apex_accent)
        )
    }

    private fun sendQuickCommand(rawText: String, clearInput: Boolean) {
        val txt = rawText.trim()
        if (txt.isBlank()) return
        if (clearInput) binding.etDashQuickCmd.setText("")
        val cid = "cmd_${UUID.randomUUID().toString().replace("-", "").take(16)}"
        activeCmdId = cid
        binding.apexOrbView.isConnecting = true
        binding.tvDashLastResult.text = "Sending “$txt” to laptop..."
        val (ok, msg) = client.sendVoiceCommand(txt, cid)
        if (!ok) {
            activeCmdId = null
            binding.apexOrbView.isConnecting = false
            binding.apexOrbView.isConnected = client.connectionState == ConnectionState.CONNECTED
            binding.tvDashLastResult.text = msg
        }
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) {
        updateHeroStatus(state)
        NavChrome.updateHeaderConnection(this, state, detail)
        NavChrome.bindBottomNav(this, NavTab.HOME)
        refreshBannerPrompt()
        if (state == ConnectionState.CONNECTED) syncTelemetry()
    }

    override fun onCommandStatus(commandId: String, status: String, message: String) {
        if (commandId == activeCmdId) binding.tvDashLastResult.text = "$status: $message"
    }

    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) {
        if (commandId == activeCmdId) {
            activeCmdId = null
            binding.apexOrbView.isConnecting = false
            binding.apexOrbView.isConnected = client.connectionState == ConnectionState.CONNECTED
            binding.tvDashLastResult.text = if (ok) responseText.ifBlank { "Completed." } else (errorText ?: "Failed.")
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
        NavChrome.bindBottomNav(this, NavTab.HOME)
    }
}
