package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityLaptopPairingBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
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

class LaptopPairingActivity : AppCompatActivity(), RemoteEventListener {

    private lateinit var binding: ActivityLaptopPairingBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private val qrLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        val raw = res.data?.getStringExtra(QrScannerActivity.EXTRA_QR_JSON) ?: return@registerForActivityResult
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
            qrLauncher.launch(Intent(this, QrScannerActivity::class.java))
        }
        binding.btnEnterCode.setOnClickListener { promptManualCodeDialog() }
        binding.btnReconnect.setOnClickListener {
            client.reconnectNow()
            Toast.makeText(this, "Reconnecting to laptop...", Toast.LENGTH_SHORT).show()
        }
        binding.btnDisconnectPair.setOnClickListener {
            client.stopConnecting()
            renderDeviceInfo()
            Toast.makeText(this, "Disconnected active socket.", Toast.LENGTH_SHORT).show()
        }
        binding.btnUnpair.setOnClickListener { confirmUnpair() }

        renderDeviceInfo()
        refreshWorkstationMeters()
    }

    override fun onStart() {
        super.onStart()
        client.setListener(this)
        renderDeviceInfo()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun renderDeviceInfo() {
        val cfg = store.loadConfig()
        updateStatePill(client.connectionState)
        if (cfg == null) {
            binding.cardConnectedDevice.visibility = View.GONE
            binding.tvHeroStatusTitle.text = "No Laptop Paired"
            binding.tvHeroStatusSub.text = "Scan your laptop's QR code or enter the 6-digit pairing code below."
        } else {
            binding.cardConnectedDevice.visibility = View.VISIBLE
            binding.tvHeroStatusTitle.text = cfg.laptopName
            val pinDisplay = (cfg.spkiSha256.ifBlank { cfg.certSha256 }).take(20)
            val diag = client.diagnoseCurrentConnection()
            binding.tvHeroStatusSub.text = if (client.connectionState == ConnectionState.CONNECTED) {
                "SPKI Pin: $pinDisplay... · ${client.transportMode}"
            } else {
                diag.formatSummary()
            }
            binding.tvPairDeviceName.text = cfg.laptopName
            val distro = store.getDistro()
            binding.tvPairDistro.text = "Operating System: ${distro.ifBlank { "Desktop" }}"
            val relayInfo = if (cfg.relayUrl.startsWith("wss://")) " · Relay E2EE Ready" else " · Local LAN TLS"
            val hostsLabel = cfg.hosts.ifEmpty { listOf(cfg.host) }.filter { it.isNotBlank() }.joinToString(", ")
            binding.tvPairEndpoint.text = "Hosts: ${hostsLabel.ifBlank { "Relay" }}:${cfg.httpsPort} (WSS ${cfg.wssPort})$relayInfo"
            binding.tvPairExpiry.text = "Session Expires: ${cfg.sessionExpiresAt}"
            store.getLastHealth()?.let { bindHealthMeters(it) }
        }
    }

    private fun refreshWorkstationMeters() {
        store.loadConfig() ?: return
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchStatusSummary() }
            res.onSuccess { st ->
                st.optJSONObject("health")?.let { h ->
                    val label = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date())
                    store.saveLastHealth(h, label)
                    bindHealthMeters(h)
                }
            }
        }
    }

    private fun bindHealthMeters(h: JSONObject) {
        val bat = h.optJSONObject("battery")
        val batPct = if (bat != null && bat.optBoolean("available", false)) bat.optDouble("percent", 0.0).toInt().coerceIn(0, 100) else 0
        binding.pbPairBattery.progress = batPct
        binding.tvPairBatteryVal.text = if (bat != null && bat.optBoolean("available", false)) "$batPct%" else "N/A"

        val cpuPct = h.optJSONObject("cpu")?.optDouble("percent", 0.0)?.toInt()?.coerceIn(0, 100) ?: 0
        binding.pbPairCpu.progress = cpuPct
        binding.tvPairCpuVal.text = "$cpuPct%"

        val memPct = h.optJSONObject("memory")?.optDouble("percent", 0.0)?.toInt()?.coerceIn(0, 100) ?: 0
        binding.pbPairRam.progress = memPct
        binding.tvPairRamVal.text = "$memPct%"

        val disk = h.optJSONArray("storage")?.optJSONObject(0)
        val diskPct = disk?.optDouble("percent", 0.0)?.toInt()?.coerceIn(0, 100) ?: 0
        binding.pbPairStorage.progress = diskPct
        binding.tvPairStorageVal.text = if (disk != null) "${disk.optDouble("free_gb", 0.0).toInt()} GB free ($diskPct%)" else "--"

        val temp = h.optJSONObject("temperature")
        binding.tvPairTempPill.text = if (temp != null && temp.optBoolean("available", false) && !temp.isNull("max_cpu_c")) {
            "${temp.optDouble("max_cpu_c", 0.0).toInt()}°C"
        } else "Temp N/A"
    }

    private fun updateStatePill(state: ConnectionState) {
        when (state) {
            ConnectionState.CONNECTED -> {
                binding.tvPairingStatePill.text = "Connected (${client.transportMode})"
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_green)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
            }
            ConnectionState.CONNECTING, ConnectionState.RECONNECTING -> {
                binding.tvPairingStatePill.text = "Connecting"
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_warning)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
            }
            ConnectionState.DISCONNECTED -> {
                binding.tvPairingStatePill.text = "Offline"
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_pill_error)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
            }
            ConnectionState.NOT_PAIRED -> {
                binding.tvPairingStatePill.text = "Not Paired"
                binding.tvPairingStatePill.setBackgroundResource(R.drawable.bg_status_pill)
                binding.tvPairingStatePill.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
            }
        }
    }

    private fun promptManualCodeDialog() {
        val pad = (18 * resources.displayMetrics.density).toInt()
        val container = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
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
        binding.tvHeroStatusSub.text = "Connecting to laptop..."
        uiScope.launch {
            val res = withContext(Dispatchers.IO) {
                val onProgress: (String) -> Unit = { msg ->
                    runOnUiThread { binding.tvHeroStatusSub.text = msg }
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
                Toast.makeText(this@LaptopPairingActivity, "Paired with ${cfg.laptopName}", Toast.LENGTH_SHORT).show()
                client.startConnecting()
                renderDeviceInfo()
            }.onFailure { err ->
                val summary = client.lastDiagnostic?.formatSummary() ?: "Pairing failed: ${err.message}"
                binding.tvHeroStatusSub.text = summary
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
                            renderDeviceInfo()
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            },
            onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
        )
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) = renderDeviceInfo()
    override fun onCommandStatus(commandId: String, status: String, message: String) = Unit
    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) = Unit
    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) = Unit
    override fun onHealthAlert(alert: JSONObject) = Unit
}
