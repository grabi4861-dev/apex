package com.linuxsujith.apexremote

import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import com.linuxsujith.apexremote.databinding.ActivityPowerControlBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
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

class PowerControlActivity : AppCompatActivity() {

    private lateinit var binding: ActivityPowerControlBinding
    private lateinit var client: ApexRemoteClient
    private lateinit var store: SecureConfigStore
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityPowerControlBinding.inflate(layoutInflater)
        setContentView(binding.root)

        client = ApexRemoteApp.client(this)
        store = SecureConfigStore(this)
        NavChrome.bindHeader(this, "POWER")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        binding.btnSendWol.setOnClickListener { sendWolPacket() }
        binding.btnPowerLock.setOnClickListener { triggerPowerAction("lock", requireBio = false) }
        binding.btnPowerRestart.setOnClickListener { triggerPowerAction("restart", requireBio = true) }
        binding.btnPowerShutdown.setOnClickListener { triggerPowerAction("shutdown", requireBio = true) }
    }

    override fun onStart() {
        super.onStart()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        refreshPowerAndWolInfo()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun refreshPowerAndWolInfo() {
        val cfg = store.loadConfig()
        binding.tvPowerTarget.text = if (cfg != null) {
            "Target Device: ${cfg.laptopName} (${cfg.host})"
        } else {
            "Target Device: No laptop paired"
        }

        // Pre-populate cached MAC/broadcast so WoL works even while laptop is asleep/off
        val cachedMac = store.getWolMac()
        if (cachedMac.isNotBlank() && binding.etWolMac.text.isBlank()) {
            binding.etWolMac.setText(cachedMac)
            binding.etWolBroadcast.setText(store.getWolBroadcast())
            binding.tvWolStatus.text = "Cached WoL status (Supported=${store.isWolSupported()}, Enabled=${store.isWolEnabled()}): ${store.getWolNote()}"
        }

        if (cfg != null && client.connectionState == ConnectionState.CONNECTED) {
            uiScope.launch {
                val res = withContext(Dispatchers.IO) { client.fetchWolInfo() }
                res.onSuccess { obj ->
                    val prim = obj.optJSONObject("primary")
                    if (prim != null) {
                        binding.etWolMac.setText(prim.optString("mac"))
                        binding.etWolBroadcast.setText(prim.optString("broadcast", "255.255.255.255"))
                    }
                    val sup = obj.optBoolean("supported", false)
                    val en = obj.optBoolean("enabled", false)
                    val note = obj.optString("note", "")
                    binding.tvWolStatus.text = "Hardware Support: ${if (sup) "Supported" else "Unsupported"} · Enabled: $en\n$note"
                }
            }
        }
    }

    private fun sendWolPacket() {
        val mac = binding.etWolMac.text.toString().trim()
        val bcast = binding.etWolBroadcast.text.toString().trim().ifBlank { "255.255.255.255" }
        if (mac.isBlank()) {
            Toast.makeText(this, "Enter laptop MAC address first.", Toast.LENGTH_SHORT).show()
            return
        }
        if (!store.isWolSupported() || !store.isWolEnabled()) {
            AlertDialog.Builder(this)
                .setTitle("Wake-on-LAN Notice")
                .setMessage("Laptop reported WoL supported=${store.isWolSupported()}, enabled=${store.isWolEnabled()}.\n${store.getWolNote()}\n\nSend Magic Packet anyway?")
                .setPositiveButton("Send Packet") { _, _ -> dispatchWol(mac, bcast) }
                .setNegativeButton("Cancel", null)
                .show()
            return
        }
        dispatchWol(mac, bcast)
    }

    private fun dispatchWol(mac: String, bcast: String) {
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.sendWakeOnLanMagicPacket(mac, bcast) }
            res.onSuccess { msg ->
                Toast.makeText(this@PowerControlActivity, msg, Toast.LENGTH_LONG).show()
            }.onFailure { err ->
                Toast.makeText(this@PowerControlActivity, "WoL failed: ${err.message}", Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun triggerPowerAction(action: String, requireBio: Boolean) {
        val cfg = store.loadConfig() ?: run {
            Toast.makeText(this, "No laptop paired.", Toast.LENGTH_SHORT).show()
            return
        }
        if (client.connectionState != ConnectionState.CONNECTED) {
            AlertDialog.Builder(this)
                .setTitle("Laptop Unavailable")
                .setMessage("${cfg.laptopName} is currently offline/unreachable. '$action' cannot be delivered.")
                .setPositiveButton("OK", null)
                .show()
            return
        }

        val confirmAndExecute: (Boolean) -> Unit = { bioOk ->
            AlertDialog.Builder(this)
                .setTitle("Confirm ${action.replaceFirstChar { it.uppercase() }}")
                .setMessage("Target Laptop: ${cfg.laptopName} (${cfg.host})\n\nAre you sure you want to $action this laptop?")
                .setPositiveButton("Confirm ${action.replaceFirstChar { it.uppercase() }}") { _, _ ->
                    uiScope.launch {
                        val res = withContext(Dispatchers.IO) {
                            client.sendPowerAction(
                                action = action,
                                targetLaptopId = cfg.laptopId,
                                confirmed = true,
                                biometricVerified = bioOk
                            )
                        }
                        res.onSuccess { obj ->
                            val ok = obj.optBoolean("ok", false)
                            val msg = obj.optString("message").ifBlank { obj.optString("error", "Power action result: $ok") }
                            Toast.makeText(this@PowerControlActivity, msg, Toast.LENGTH_LONG).show()
                        }.onFailure { err ->
                            Toast.makeText(this@PowerControlActivity, "Delivery failed: ${err.message}", Toast.LENGTH_LONG).show()
                        }
                    }
                }
                .setNegativeButton("Cancel", null)
                .show()
        }

        val mustPrompt = (requireBio || store.isPowerConfirmRequired()) &&
            store.isBiometricRequired() &&
            BiometricAuthHelper.canAuthenticate(this, allowDeviceCredential = store.isDeviceCredentialFallbackAllowed())

        if (mustPrompt) {
            BiometricAuthHelper.authenticate(
                this,
                title = "Authorize Laptop ${action.replaceFirstChar { it.uppercase() }}",
                subtitle = "Biometric verification required before power action on ${cfg.laptopName}",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = { confirmAndExecute(true) },
                onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
            )
        } else {
            val unlocked = ApexRemoteApp.app(this).isSessionUnlocked
            if (!unlocked && store.isBiometricRequired()) {
                Toast.makeText(this, "Biometric verification required.", Toast.LENGTH_SHORT).show()
            } else {
                confirmAndExecute(unlocked)
            }
        }
    }
}
