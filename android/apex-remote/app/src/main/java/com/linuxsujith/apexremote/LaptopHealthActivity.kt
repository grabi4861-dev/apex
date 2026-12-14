package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.View
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityLaptopHealthBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.network.RemoteEventListener
import com.linuxsujith.apexremote.notifications.NotificationHelper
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
import java.util.Locale

class LaptopHealthActivity : AppCompatActivity(), RemoteEventListener {

    private lateinit var binding: ActivityLaptopHealthBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityLaptopHealthBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        NavChrome.bindHeader(this, "SYSTEM")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        setupCardToggle(binding.cardBattery, binding.tvBatteryDetails)
        setupCardToggle(binding.cardTemperature, binding.tvTempDetails)
        setupCardToggle(binding.cardStorage, binding.tvStorageDetails)
        setupCardToggle(binding.cardMemory, binding.tvMemoryDetails)
        setupCardToggle(binding.cardCpu, binding.tvCpuDetails)

        binding.btnRefreshHealth.setOnClickListener { loadHealth() }
        handleNotificationIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleNotificationIntent(intent)
    }

    override fun onStart() {
        super.onStart()
        client.setListener(this)
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        NavChrome.bindBottomNav(this, NavTab.HOME)
        loadHealth()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun setupCardToggle(card: View, details: TextView) {
        card.setOnClickListener {
            details.visibility = if (details.visibility == View.VISIBLE) View.GONE else View.VISIBLE
        }
    }

    private fun handleNotificationIntent(intent: Intent?) {
        if (intent == null) return
        val title = intent.getStringExtra(NotificationHelper.EXTRA_ALERT_TITLE).orEmpty()
        val msg = intent.getStringExtra(NotificationHelper.EXTRA_ALERT_MESSAGE).orEmpty()
        val time = intent.getStringExtra(NotificationHelper.EXTRA_ALERT_TIME).orEmpty()
        val laptop = intent.getStringExtra(NotificationHelper.EXTRA_LAPTOP_NAME).orEmpty()
        val focus = intent.getStringExtra(NotificationHelper.EXTRA_FOCUS_CATEGORY).orEmpty().lowercase(Locale.US)

        if (title.isNotBlank() || msg.isNotBlank()) {
            binding.cardAlertBanner.visibility = View.VISIBLE
            binding.tvHealthAlertTitle.text = title.ifBlank { "Laptop Alert" }
            binding.tvHealthAlertMessage.text = msg
            binding.tvHealthAlertMeta.text = listOfNotNull(
                laptop.takeIf { it.isNotBlank() },
                time.takeIf { it.isNotBlank() }
            ).joinToString(" · ")
        }

        when (focus) {
            "battery" -> binding.tvBatteryDetails.visibility = View.VISIBLE
            "temperature" -> binding.tvTempDetails.visibility = View.VISIBLE
            "storage" -> binding.tvStorageDetails.visibility = View.VISIBLE
            "memory" -> binding.tvMemoryDetails.visibility = View.VISIBLE
            "cpu" -> binding.tvCpuDetails.visibility = View.VISIBLE
        }
    }

    private fun loadHealth() {
        val cfg = store.loadConfig()
        if (cfg == null) {
            binding.tvHealthHostLine.text = "Pair a laptop first to read real-time system health."
            return
        }
        binding.tvHealthHostLine.text = "Querying ${cfg.laptopName}..."
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchHealthReport() }
            res.onSuccess { h ->
                bindReport(h)
            }.onFailure { err ->
                binding.tvHealthHostLine.text = "${cfg.laptopName} · Offline (${err.message ?: "unreachable"})"
            }
        }
    }

    private fun bindReport(h: JSONObject) {
        val host = h.optString("hostname", store.loadConfig()?.laptopName ?: "APEX Laptop")
        val distro = h.optString("distro", "Linux")
        val ts = h.optString("timestamp", "").takeLast(14)
        binding.tvHealthHostLine.text = "$host · $distro · Synced $ts"

        // Battery
        val bat = h.optJSONObject("battery") ?: JSONObject()
        if (bat.optBoolean("available", false)) {
            val pct = bat.optDouble("percent", 0.0).toInt()
            val state = bat.optString("state", "unknown")
            val plugged = bat.optBoolean("power_plugged", false)
            binding.tvBatteryPrimary.text = "$pct%"
            binding.pbBattery.progress = pct.coerceIn(0, 100)
            binding.tvBatteryBadge.text = state.uppercase(Locale.US)
            styleBadge(binding.tvBatteryBadge, when {
                pct <= 15 && !plugged -> "critical"
                pct <= 25 && !plugged -> "warning"
                else -> "ok"
            })
            val secs = bat.optInt("secs_left", -1)
            val minsStr = if (secs > 0) "${secs / 60} min remaining" else if (plugged) "AC Adapter Connected" else "Calculating"
            binding.tvBatteryDetails.text = "State: $state\nPower Plugged: ${if (plugged) "Yes" else "No"}\nEstimate: $minsStr"
        } else {
            binding.tvBatteryPrimary.text = "Unavailable"
            binding.pbBattery.progress = 0
            binding.tvBatteryBadge.text = "UNAVAILABLE"
            styleBadge(binding.tvBatteryBadge, "muted")
            binding.tvBatteryDetails.text = bat.optString("message", "No accessible battery detected.")
        }

        // Temperature
        val temp = h.optJSONObject("temperature") ?: JSONObject()
        if (temp.optBoolean("available", false) && !temp.isNull("max_cpu_c")) {
            val maxC = temp.optDouble("max_cpu_c", 0.0)
            binding.tvTempPrimary.text = String.format(Locale.US, "%.1f °C", maxC)
            binding.pbTemp.progress = maxC.toInt().coerceIn(0, 100)
            val sev = when {
                maxC >= 92.0 -> "critical"
                maxC >= 80.0 -> "warning"
                else -> "ok"
            }
            binding.tvTempBadge.text = when (sev) {
                "critical" -> "CRITICAL"
                "warning" -> "WARM"
                else -> "OPTIMAL"
            }
            styleBadge(binding.tvTempBadge, sev)
            val sensors = temp.optJSONArray("sensors")
            val sb = StringBuilder()
            if (sensors != null) {
                for (i in 0 until minOf(sensors.length(), 6)) {
                    val s = sensors.optJSONObject(i) ?: continue
                    sb.append("${s.optString("chip")} · ${s.optString("label")}: ${s.optDouble("current_c")}°C\n")
                }
            }
            binding.tvTempDetails.text = sb.toString().trim().ifBlank { "Active thermal sensor: $maxC °C" }
        } else {
            binding.tvTempPrimary.text = "Unavailable"
            binding.pbTemp.progress = 0
            binding.tvTempBadge.text = "UNAVAILABLE"
            styleBadge(binding.tvTempBadge, "muted")
            binding.tvTempDetails.text = temp.optString("message", "No thermal sensors available.")
        }

        // Storage
        val disks = h.optJSONArray("storage")
        if (disks != null && disks.length() > 0) {
            val root = disks.getJSONObject(0)
            val freeGb = root.optDouble("free_gb", 0.0)
            val totalGb = root.optDouble("total_gb", 0.0)
            val pctUsed = root.optDouble("percent_used", 0.0).toInt()
            binding.tvStoragePrimary.text = String.format(Locale.US, "%.1f GB free", freeGb)
            binding.pbStorage.progress = pctUsed.coerceIn(0, 100)
            val sev = when {
                freeGb <= 4.0 || pctUsed >= 95 -> "critical"
                freeGb <= 10.0 || pctUsed >= 88 -> "warning"
                else -> "ok"
            }
            binding.tvStorageBadge.text = "$pctUsed% USED"
            styleBadge(binding.tvStorageBadge, sev)
            val sb = StringBuilder()
            for (i in 0 until disks.length()) {
                val d = disks.optJSONObject(i) ?: continue
                sb.append("${d.optString("mountpoint")} (${d.optString("fstype")}): ${d.optDouble("free_gb")} / ${d.optDouble("total_gb")} GB free (${d.optDouble("percent_used")}% used)\n")
            }
            binding.tvStorageDetails.text = sb.toString().trim()
        } else {
            binding.tvStoragePrimary.text = "Unavailable"
            binding.tvStorageBadge.text = "UNAVAILABLE"
            styleBadge(binding.tvStorageBadge, "muted")
        }

        // Memory
        val mem = h.optJSONObject("memory") ?: JSONObject()
        val memPct = mem.optDouble("percent", 0.0)
        val usedGb = mem.optDouble("used_gb", 0.0)
        val totalGb = mem.optDouble("total_gb", 0.0)
        binding.tvMemoryPrimary.text = String.format(Locale.US, "%.1f%% (%.2f / %.1f GB)", memPct, usedGb, totalGb)
        binding.pbMemory.progress = memPct.toInt().coerceIn(0, 100)
        val memSev = if (memPct >= 90.0) "critical" else if (memPct >= 75.0) "warning" else "ok"
        binding.tvMemoryBadge.text = if (memPct >= 85.0) "HIGH" else "HEALTHY"
        styleBadge(binding.tvMemoryBadge, memSev)
        val heavy = h.optJSONArray("heavy_processes")
        val procLines = StringBuilder("Available: ${mem.optDouble("available_gb")} GB · Swap: ${mem.optDouble("swap_used_gb")} / ${mem.optDouble("swap_total_gb")} GB\n")
        if (heavy != null && heavy.length() > 0) {
            procLines.append("Top Processes:\n")
            for (i in 0 until minOf(heavy.length(), 4)) {
                val p = heavy.optJSONObject(i) ?: continue
                procLines.append("• ${p.optString("name")} (${p.optDouble("cpu_percent")}% CPU · ${p.optDouble("memory_mb")} MB)\n")
            }
        }
        binding.tvMemoryDetails.text = procLines.toString().trim()

        // CPU
        val cpu = h.optJSONObject("cpu") ?: JSONObject()
        val cpuPct = cpu.optDouble("percent", 0.0)
        binding.tvCpuPrimary.text = String.format(Locale.US, "%.1f%%", cpuPct)
        binding.pbCpu.progress = cpuPct.toInt().coerceIn(0, 100)
        val cpuSev = if (cpuPct >= 90.0) "critical" else if (cpuPct >= 75.0) "warning" else "ok"
        binding.tvCpuBadge.text = if (cpuPct >= 75.0) "BUSY" else "NORMAL"
        styleBadge(binding.tvCpuBadge, cpuSev)
        val freq = if (!cpu.isNull("freq_ghz")) "${cpu.optDouble("freq_ghz")} GHz" else "Auto"
        binding.tvCpuDetails.text = "Physical/Logical Cores: ${cpu.optInt("cores_physical", 0)} / ${cpu.optInt("cores_logical", 0)}\nFrequency: $freq\nUptime: ${h.optDouble("uptime_hours", 0.0)} hrs"
    }

    private fun styleBadge(tv: TextView, level: String) {
        when (level) {
            "critical" -> {
                tv.setBackgroundResource(R.drawable.bg_pill_error)
                tv.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
            }
            "warning" -> {
                tv.setBackgroundResource(R.drawable.bg_pill_warning)
                tv.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
            }
            "ok" -> {
                tv.setBackgroundResource(R.drawable.bg_pill_green)
                tv.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
            }
            else -> {
                tv.setBackgroundResource(R.drawable.bg_status_pill)
                tv.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
            }
        }
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) {
        NavChrome.updateHeaderConnection(this, state, detail)
    }

    override fun onCommandStatus(commandId: String, status: String, message: String) = Unit
    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) = Unit
    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) = Unit
    override fun onHealthAlert(alert: JSONObject) {
        NavChrome.bindBottomNav(this, NavTab.HOME)
    }
}
