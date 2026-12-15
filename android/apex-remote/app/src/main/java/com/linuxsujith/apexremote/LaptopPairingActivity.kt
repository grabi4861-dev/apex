package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityLaptopPairingBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.network.DiscoveredLaptop
import com.linuxsujith.apexremote.network.RemoteEventListener
import com.linuxsujith.apexremote.security.BiometricAuthHelper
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
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class LaptopPairingActivity : AppCompatActivity(), RemoteEventListener {

    private lateinit var binding: ActivityLaptopPairingBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private var uiOverrideState: ConnectionState? = null
    private var uiOverrideDetail: String = ""

    private val qrLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        uiOverrideState = null
        uiOverrideDetail = ""
        val raw = res.data?.getStringExtra(QrScannerActivity.EXTRA_QR_JSON)
        if (raw == null) {
            renderDeviceInfo()
            return@registerForActivityResult
        }
        pairWithInput(raw)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityLaptopPairingBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        NavChrome.bindBottomNav(this, NavTab.DEVICES)
        binding.btnBackPairing.setOnClickListener { finish() }

        binding.btnScanQr.setOnClickListener {
            uiOverrideState = ConnectionState.QR_SCANNING
            uiOverrideDetail = "QR scanning"
            renderDeviceInfo()
            qrLauncher.launch(Intent(this, QrScannerActivity::class.java))
        }
        binding.btnEnterCode.setOnClickListener { promptManualCodeDialog() }
        binding.btnSearchLan.setOnClickListener { searchLocalNetwork() }
        binding.btnReconnect.setOnClickListener {
            uiOverrideState = null
            uiOverrideDetail = ""
            client.reconnectNow()
            Toast.makeText(this, "Reconnecting to workstation...", Toast.LENGTH_SHORT).show()
            renderDeviceInfo()
        }
        binding.btnDisconnectPair.setOnClickListener {
            uiOverrideState = null
            uiOverrideDetail = ""
            client.stopConnecting()
            renderDeviceInfo()
            Toast.makeText(this, "Disconnected active link.", Toast.LENGTH_SHORT).show()
        }
        binding.btnUnpair.setOnClickListener { confirmUnpair() }
        binding.btnOpenFullHealth.setOnClickListener {
            startActivity(Intent(this, LaptopHealthActivity::class.java))
        }

        renderDeviceInfo()
        refreshWorkstationMeters()
    }

    override fun onStart() {
        super.onStart()
        client.setListener(this)
        renderDeviceInfo()
        refreshWorkstationMeters()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun effectiveState(): ConnectionState = uiOverrideState ?: client.connectionState

    private fun renderDeviceInfo() {
        val cfg = store.loadConfig()
        val state = effectiveState()
        val netStatus = client.networkStatusLabel()
        binding.tvNetworkTopBadge.text = if (client.hasActiveNetwork()) {
            netStatus.substringBefore(" (")
        } else {
            "Offline"
        }

        updateStatePill(state)

        if (cfg == null) {
            binding.cardConnectedDevice.visibility = View.GONE
            when (state) {
                ConnectionState.SEARCHING -> {
                    binding.tvHeroStatusTitle.text = "Searching for Devices"
                    binding.tvHeroStatusSub.text = uiOverrideDetail.ifBlank {
                        "Scanning local Wi-Fi and mDNS for APEX workstations..."
                    }
                }
                ConnectionState.QR_SCANNING -> {
                    binding.tvHeroStatusTitle.text = "QR Scanning"
                    binding.tvHeroStatusSub.text = "Point your camera at the QR code shown in APEX Desktop."
                }
                ConnectionState.PAIRING -> {
                    binding.tvHeroStatusTitle.text = "Pairing Device"
                    binding.tvHeroStatusSub.text = uiOverrideDetail.ifBlank { "Negotiating pinned TLS pairing..." }
                }
                ConnectionState.WAITING_FOR_APPROVAL -> {
                    binding.tvHeroStatusTitle.text = "Waiting for Approval"
                    binding.tvHeroStatusSub.text = uiOverrideDetail.ifBlank { "Approve this phone on your workstation screen." }
                }
                ConnectionState.CONNECTION_FAILED -> {
                    binding.tvHeroStatusTitle.text = "Connection Failed"
                    binding.tvHeroStatusSub.text = uiOverrideDetail.ifBlank {
                        client.lastDiagnostic?.formatSummary() ?: "Unable to complete workstation pairing."
                    }
                }
                ConnectionState.DEVICE_UNAVAILABLE -> {
                    binding.tvHeroStatusTitle.text = "Device Unavailable"
                    binding.tvHeroStatusSub.text = uiOverrideDetail.ifBlank {
                        "No reachable APEX workstation responded on the local network."
                    }
                }
                else -> {
                    binding.tvHeroStatusTitle.text = "No Devices Connected"
                    binding.tvHeroStatusSub.text = "Scan your laptop's QR code, enter the 6-digit pairing code, or search your local network."
                }
            }
        } else {
            binding.cardConnectedDevice.visibility = View.VISIBLE
            binding.tvHeroStatusTitle.text = cfg.laptopName
            val pinDisplay = (cfg.spkiSha256.ifBlank { cfg.certSha256 }).take(16)
            val diag = client.diagnoseCurrentConnection()

            binding.tvHeroStatusSub.text = when (state) {
                ConnectionState.CONNECTED -> "SPKI Pin: $pinDisplay... · ${client.transportMode}"
                ConnectionState.SEARCHING -> uiOverrideDetail.ifBlank { "Searching for devices on LAN..." }
                ConnectionState.QR_SCANNING -> "Scanning QR code to re-pair..."
                ConnectionState.PAIRING -> uiOverrideDetail.ifBlank { "Pairing with workstation..." }
                ConnectionState.WAITING_FOR_APPROVAL -> uiOverrideDetail.ifBlank { "Approve pairing on ${cfg.laptopName}..." }
                ConnectionState.CONNECTING -> "Establishing encrypted session with ${cfg.laptopName}..."
                ConnectionState.RECONNECTING -> "Reconnecting to ${cfg.laptopName}..."
                ConnectionState.DISCONNECTED -> "Link disconnected manually. Tap Reconnect to resume."
                ConnectionState.CONNECTION_FAILED,
                ConnectionState.DEVICE_UNAVAILABLE -> diag.formatSummary()
                ConnectionState.NOT_PAIRED -> "Not paired."
            }

            binding.tvPairDeviceName.text = cfg.laptopName
            val distro = store.getDistro()
            binding.tvPairDistro.text = "Operating System: ${distro.ifBlank { "Unavailable (sync to detect)" }}"
            binding.tvPairConnectionVal.text = stateLabel(state)
            binding.tvPairNetworkVal.text = netStatus
            val lastConn = store.getLastConnectedAt()
            binding.tvPairLastConnectedVal.text = when {
                state == ConnectionState.CONNECTED -> lastConn.ifBlank { "Active now" }
                lastConn.isNotBlank() -> lastConn
                else -> "Never"
            }

            val relayInfo = if (cfg.relayUrl.startsWith("wss://")) " · Relay E2EE" else " · LAN TLS"
            val hostsLabel = cfg.hosts.ifEmpty { listOf(cfg.host) }.filter { it.isNotBlank() }.joinToString(", ")
            binding.tvPairEndpoint.text = "Hosts: ${hostsLabel.ifBlank { "Relay" }}:${cfg.httpsPort} (WSS ${cfg.wssPort})$relayInfo"
            binding.tvPairExpiry.text = "Session Expires: ${cfg.sessionExpiresAt.ifBlank { "Unavailable" }}"

            val hasCachedHealth = store.getLastHealth()
            if (hasCachedHealth != null) {
                bindHealthMeters(hasCachedHealth)
            } else {
                resetMetersToUnavailable()
            }
        }
    }

    private fun stateLabel(state: ConnectionState): String = when (state) {
        ConnectionState.NOT_PAIRED -> "No devices connected"
        ConnectionState.SEARCHING -> "Searching for devices"
        ConnectionState.QR_SCANNING -> "QR scanning"
        ConnectionState.PAIRING -> "Pairing"
        ConnectionState.WAITING_FOR_APPROVAL -> "Waiting for approval"
        ConnectionState.CONNECTING -> "Connecting"
        ConnectionState.CONNECTED -> "Connected (${client.transportMode})"
        ConnectionState.DISCONNECTED -> "Disconnected"
        ConnectionState.RECONNECTING -> "Reconnecting"
        ConnectionState.CONNECTION_FAILED -> "Connection failed"
        ConnectionState.DEVICE_UNAVAILABLE -> "Device unavailable"
    }

    private fun refreshWorkstationMeters() {
        store.loadConfig() ?: return
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchStatusSummary() }
            res.onSuccess { st ->
                val health = st.optJSONObject("health")
                if (health != null) {
                    val distro = health.optString("distro", "")
                    if (distro.isNotBlank()) store.saveDistro(distro)
                    val label = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(Date())
                    store.saveLastHealth(health, SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date()))
                    store.saveLastConnectedAt(label)
                    renderDeviceInfo()
                    bindHealthMeters(health)
                }
            }
        }
    }

    private fun resetMetersToUnavailable() {
        binding.pbPairBattery.progress = 0
        binding.tvPairBatteryVal.text = "Unavailable"
        binding.pbPairCpu.progress = 0
        binding.tvPairCpuVal.text = "Unavailable"
        binding.pbPairRam.progress = 0
        binding.tvPairRamVal.text = "Unavailable"
        binding.pbPairStorage.progress = 0
        binding.tvPairStorageVal.text = "Unavailable"
        binding.pbPairTemp.progress = 0
        binding.tvPairTempVal.text = "Unavailable"
        binding.tvPairTempPill.text = "Temp --"
    }

    private fun bindHealthMeters(h: JSONObject) {
        val bat = h.optJSONObject("battery")
        if (bat != null && bat.optBoolean("available", false)) {
            val batPct = bat.optDouble("percent", 0.0).toInt().coerceIn(0, 100)
            val plugged = bat.optBoolean("power_plugged", false)
            binding.pbPairBattery.progress = batPct
            binding.tvPairBatteryVal.text = if (plugged) "$batPct% (AC)" else "$batPct%"
        } else {
            binding.pbPairBattery.progress = 0
            binding.tvPairBatteryVal.text = "Unavailable"
        }

        val cpu = h.optJSONObject("cpu")
        if (cpu != null && cpu.has("percent")) {
            val cpuPct = cpu.optDouble("percent", 0.0)
            binding.pbPairCpu.progress = cpuPct.toInt().coerceIn(0, 100)
            binding.tvPairCpuVal.text = String.format(Locale.US, "%.1f%%", cpuPct)
        } else {
            binding.pbPairCpu.progress = 0
            binding.tvPairCpuVal.text = "Unavailable"
        }

        val mem = h.optJSONObject("memory")
        if (mem != null && mem.has("percent")) {
            val memPct = mem.optDouble("percent", 0.0)
            val usedGb = mem.optDouble("used_gb", 0.0)
            val totalGb = mem.optDouble("total_gb", 0.0)
            binding.pbPairRam.progress = memPct.toInt().coerceIn(0, 100)
            binding.tvPairRamVal.text = if (totalGb > 0.0) {
                String.format(Locale.US, "%.1f%% (%.1f/%.1f GB)", memPct, usedGb, totalGb)
            } else {
                String.format(Locale.US, "%.1f%%", memPct)
            }
        } else {
            binding.pbPairRam.progress = 0
            binding.tvPairRamVal.text = "Unavailable"
        }

        val disk = h.optJSONArray("storage")?.optJSONObject(0)
        if (disk != null) {
            val diskPct = when {
                disk.has("percent_used") -> disk.optDouble("percent_used", 0.0)
                else -> disk.optDouble("percent", 0.0)
            }
            val freeGb = disk.optDouble("free_gb", 0.0)
            binding.pbPairStorage.progress = diskPct.toInt().coerceIn(0, 100)
            binding.tvPairStorageVal.text = String.format(Locale.US, "%.1f GB free (%.0f%% used)", freeGb, diskPct)
        } else {
            binding.pbPairStorage.progress = 0
            binding.tvPairStorageVal.text = "Unavailable"
        }

        val temp = h.optJSONObject("temperature")
        if (temp != null && temp.optBoolean("available", false) && !temp.isNull("max_cpu_c")) {
            val maxC = temp.optDouble("max_cpu_c", 0.0)
            binding.pbPairTemp.progress = maxC.toInt().coerceIn(0, 100)
            binding.tvPairTempVal.text = String.format(Locale.US, "%.1f °C", maxC)
            binding.tvPairTempPill.text = String.format(Locale.US, "%.0f °C", maxC)
        } else {
            binding.pbPairTemp.progress = 0
            binding.tvPairTempVal.text = "Unavailable"
            binding.tvPairTempPill.text = "Temp N/A"
        }
    }

    private fun updateStatePill(state: ConnectionState) {
        binding.tvPairingStatePill.text = stateLabel(state)
        when (state) {
            ConnectionState.CONNECTED -> {
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_green)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
            }
            ConnectionState.SEARCHING,
            ConnectionState.QR_SCANNING,
            ConnectionState.PAIRING,
            ConnectionState.WAITING_FOR_APPROVAL,
            ConnectionState.CONNECTING,
            ConnectionState.RECONNECTING -> {
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_warning)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
            }
            ConnectionState.CONNECTION_FAILED,
            ConnectionState.DEVICE_UNAVAILABLE,
            ConnectionState.DISCONNECTED -> {
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_error)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
            }
            ConnectionState.NOT_PAIRED -> {
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_status_pill)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
            }
        }
    }

    private fun searchLocalNetwork() {
        if (!client.hasActiveNetwork()) {
            uiOverrideState = ConnectionState.DEVICE_UNAVAILABLE
            uiOverrideDetail = "No active Wi-Fi network. Connect phone and laptop to the same Wi-Fi."
            renderDeviceInfo()
            return
        }
        uiOverrideState = ConnectionState.SEARCHING
        uiOverrideDetail = "Broadcasting discovery probe on local network..."
        binding.cardDiscoveredDevices.visibility = View.GONE
        renderDeviceInfo()

        uiScope.launch {
            val found = withContext(Dispatchers.IO) { client.discoverAllLaptopsOnLan() }
            if (found.isEmpty()) {
                uiOverrideState = ConnectionState.DEVICE_UNAVAILABLE
                uiOverrideDetail = "No APEX workstations discovered on this Wi-Fi network."
                binding.cardDiscoveredDevices.visibility = View.GONE
                renderDeviceInfo()
            } else {
                uiOverrideState = null
                uiOverrideDetail = ""
                renderDeviceInfo()
                renderDiscoveredList(found)
            }
        }
    }

    private fun renderDiscoveredList(items: List<DiscoveredLaptop>) {
        binding.cardDiscoveredDevices.visibility = View.VISIBLE
        binding.llDiscoveredList.removeAllViews()
        val pad = (12 * resources.displayMetrics.density).toInt()
        for (item in items) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setBackgroundResource(R.drawable.bg_card_inner)
                setPadding(pad, pad, pad, pad)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { bottomMargin = (8 * resources.displayMetrics.density).toInt() }
            }
            val info = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val title = TextView(this).apply {
                text = item.laptopName
                textSize = 14f
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
                setTypeface(typeface, android.graphics.Typeface.BOLD)
            }
            val sub = TextView(this).apply {
                text = "${item.host}:${item.httpsPort}"
                textSize = 12f
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
            }
            info.addView(title)
            info.addView(sub)

            val pairBtn = TextView(this).apply {
                text = "Pair"
                textSize = 12f
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_accent))
                setBackgroundResource(R.drawable.bg_btn_primary)
                setPadding(pad, (8 * resources.displayMetrics.density).toInt(), pad, (8 * resources.displayMetrics.density).toInt())
                setTypeface(typeface, android.graphics.Typeface.BOLD)
                setOnClickListener { promptPairDiscoveredDevice(item) }
            }
            row.addView(info)
            row.addView(pairBtn)
            binding.llDiscoveredList.addView(row)
        }
    }

    private fun promptPairDiscoveredDevice(item: DiscoveredLaptop) {
        val input = EditText(this).apply {
            hint = "6-digit APX code from ${item.laptopName}"
            setTextColor(ContextCompat.getColor(this@LaptopPairingActivity, R.color.apex_on_surface))
        }
        AlertDialog.Builder(this)
            .setTitle("Pair with ${item.laptopName}")
            .setMessage("Enter the 6-digit APX pairing code shown on ${item.laptopName} (${item.host}:${item.httpsPort}):")
            .setView(input)
            .setPositiveButton("Pair") { _, _ ->
                val code = input.text.toString().trim()
                if (code.isNotBlank()) {
                    pairWithInput(code, manualHost = item.host, manualPort = item.httpsPort, manualRelayUrl = item.relayUrl)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun promptManualCodeDialog() {
        val pad = (18 * resources.displayMetrics.density).toInt()
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad / 2, pad, 0)
        }
        val codeInput = EditText(this).apply {
            hint = "Pairing code (e.g. APX-482910) or QR JSON"
            setTextColor(ContextCompat.getColor(this@LaptopPairingActivity, R.color.apex_on_surface))
        }
        val ipInput = EditText(this).apply {
            hint = "Laptop LAN IP (optional, leave blank to auto-discover)"
            setTextColor(ContextCompat.getColor(this@LaptopPairingActivity, R.color.apex_on_surface))
        }
        val portInput = EditText(this).apply {
            hint = "HTTPS Port (default 8765)"
            setText("8765")
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
            setTextColor(ContextCompat.getColor(this@LaptopPairingActivity, R.color.apex_on_surface))
        }
        val relayInput = EditText(this).apply {
            hint = "WSS Relay URL (optional, wss://... for off-LAN)"
            setTextColor(ContextCompat.getColor(this@LaptopPairingActivity, R.color.apex_on_surface))
        }
        container.addView(codeInput)
        container.addView(ipInput)
        container.addView(portInput)
        container.addView(relayInput)

        AlertDialog.Builder(this)
            .setTitle("Pair with Code or Manual IP")
            .setMessage("Enter the 6-digit APX code from your laptop (leave IP blank on same Wi-Fi, or enter Laptop IP + Port, or WSS Relay URL for off-LAN).")
            .setView(container)
            .setPositiveButton("Pair") { _, _ ->
                val raw = codeInput.text.toString().trim()
                val host = ipInput.text.toString().trim()
                val port = portInput.text.toString().trim().toIntOrNull() ?: 8765
                val relay = relayInput.text.toString().trim()
                if (raw.isNotBlank()) pairWithInput(raw, manualHost = host, manualPort = port, manualRelayUrl = relay)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun pairWithInput(
        raw: String,
        manualHost: String = "",
        manualPort: Int = 8765,
        manualRelayUrl: String = ""
    ) {
        uiOverrideState = ConnectionState.PAIRING
        uiOverrideDetail = "Connecting to workstation..."
        renderDeviceInfo()

        uiScope.launch {
            val res = withContext(Dispatchers.IO) {
                val onProgress: (String) -> Unit = { msg ->
                    runOnUiThread {
                        uiOverrideDetail = msg
                        when {
                            msg.contains("Searching", ignoreCase = true) -> uiOverrideState = ConnectionState.SEARCHING
                            msg.contains("Waiting for approval", ignoreCase = true) || msg.contains("Approve", ignoreCase = true) ->
                                uiOverrideState = ConnectionState.WAITING_FOR_APPROVAL
                            else -> uiOverrideState = ConnectionState.PAIRING
                        }
                        renderDeviceInfo()
                    }
                }
                if (raw.trim().startsWith("{")) {
                    client.pairWithQrJson(raw, onProgress = onProgress)
                } else {
                    client.pairWithShortCode(
                        raw,
                        manualHost = manualHost,
                        manualPort = manualPort,
                        manualRelayUrl = manualRelayUrl,
                        onProgress = onProgress
                    )
                }
            }
            res.onSuccess { cfg ->
                uiOverrideState = null
                uiOverrideDetail = ""
                binding.cardDiscoveredDevices.visibility = View.GONE
                Toast.makeText(this@LaptopPairingActivity, "Paired with ${cfg.laptopName}", Toast.LENGTH_SHORT).show()
                client.startConnecting()
                renderDeviceInfo()
                refreshWorkstationMeters()
            }.onFailure { err ->
                val summary = client.lastDiagnostic?.formatSummary() ?: "Pairing failed: ${err.message}"
                uiOverrideState = ConnectionState.CONNECTION_FAILED
                uiOverrideDetail = summary
                renderDeviceInfo()
                Toast.makeText(this@LaptopPairingActivity, summary, Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun confirmUnpair() {
        BiometricAuthHelper.authenticate(
            this,
            title = "Revoke Paired Device",
            subtitle = "Biometric verification required before revoking laptop pairing",
            allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
            onSuccess = {
                AlertDialog.Builder(this)
                    .setTitle("Unpair Laptop")
                    .setMessage("Revoke this phone's access token from the laptop immediately?")
                    .setPositiveButton("Unpair") { _, _ ->
                        uiScope.launch {
                            withContext(Dispatchers.IO) { client.unpairLaptop() }
                            uiOverrideState = null
                            uiOverrideDetail = ""
                            renderDeviceInfo()
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            },
            onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
        )
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) {
        if (state == ConnectionState.CONNECTED) {
            uiOverrideState = null
            uiOverrideDetail = ""
            refreshWorkstationMeters()
        }
        renderDeviceInfo()
    }

    override fun onCommandStatus(commandId: String, status: String, message: String) = Unit
    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) = Unit
    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) = Unit
    override fun onHealthAlert(alert: JSONObject) = Unit
}
