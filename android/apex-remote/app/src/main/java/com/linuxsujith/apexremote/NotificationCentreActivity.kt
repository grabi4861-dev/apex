package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityNotificationCentreBinding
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

class NotificationCentreActivity : AppCompatActivity(), RemoteEventListener {

    private lateinit var binding: ActivityNotificationCentreBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityNotificationCentreBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        NavChrome.bindBottomNav(this, NavTab.ALERTS)
        binding.btnBackNotifs.setOnClickListener { finish() }
        binding.btnAlertPrefs.setOnClickListener {
            startActivity(Intent(this, SettingsActivity::class.java))
        }
        binding.btnClearAllAlerts.setOnClickListener {
            uiScope.launch {
                store.removeAlert(null)
                if (store.isPaired()) {
                    withContext(Dispatchers.IO) { client.clearAlertsOnServer(null) }
                }
                renderAlerts()
                NavChrome.bindBottomNav(this@NotificationCentreActivity, NavTab.ALERTS)
            }
        }
        binding.btnMarkAllRead.setOnClickListener {
            uiScope.launch {
                store.markAlertRead(null)
                if (store.isPaired()) {
                    withContext(Dispatchers.IO) { client.markAlertsReadOnServer(null) }
                }
                renderAlerts()
                NavChrome.bindBottomNav(this@NotificationCentreActivity, NavTab.ALERTS)
            }
        }
        binding.btnSendTestNotif.setOnClickListener {
            if (!store.isPaired()) {
                Toast.makeText(this, "Pair a laptop first to dispatch a live alert.", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            uiScope.launch {
                val res = withContext(Dispatchers.IO) { client.sendTestAlert() }
                res.onSuccess {
                    Toast.makeText(this@NotificationCentreActivity, "Test notification posted to Android shade.", Toast.LENGTH_SHORT).show()
                    renderAlerts()
                }.onFailure { err ->
                    Toast.makeText(this@NotificationCentreActivity, "Could not reach laptop: ${err.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        client.setListener(this)
        NavChrome.bindBottomNav(this, NavTab.ALERTS)
        renderAlerts()
        if (store.isPaired()) {
            uiScope.launch {
                withContext(Dispatchers.IO) { client.fetchAllAlerts() }
                renderAlerts()
            }
        }
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun renderAlerts() {
        val container = binding.alertsListContainer
        container.removeAllViews()
        val alerts = store.getAlertHistory()
        val unread = alerts.count { !it.optBoolean("acknowledged", false) }
        binding.tvAlertsSummary.text = "${alerts.size} alerts · $unread unread"

        if (alerts.isEmpty()) {
            val empty = TextView(this).apply {
                text = "No laptop alerts yet. Low battery, thermal, storage, RAM, CPU, and break reminders will appear here and in the Android notification shade."
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
                textSize = 13f
                setPadding(dp(16), dp(20), dp(16), dp(20))
                setBackgroundResource(R.drawable.bg_card)
            }
            container.addView(empty)
            return
        }

        for (alert in alerts) {
            container.addView(buildAlertCard(alert))
        }
    }

    private fun buildAlertCard(alert: JSONObject): View {
        val alertId = alert.optString("alert_id", "")
        val category = alert.optString("category", "info").lowercase(Locale.US)
        val severity = alert.optString("severity", "info").lowercase(Locale.US)
        val title = alert.optString("title", "APEX Alert")
        val message = alert.optString("message", "")
        val ts = alert.optString("created_at", "")
        val read = alert.optBoolean("acknowledged", false)

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_card)
            setPadding(dp(14), dp(14), dp(14), dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }

        val topRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }

        val iconRes = when (category) {
            "battery" -> R.drawable.ic_battery
            "temperature" -> R.drawable.ic_thermostat
            "storage" -> R.drawable.ic_storage
            "memory" -> R.drawable.ic_memory
            "cpu" -> R.drawable.ic_cpu
            "rest" -> R.drawable.ic_break
            else -> R.drawable.ic_notifications
        }
        val tintColor = when (severity) {
            "critical" -> R.color.apex_error
            "warning" -> R.color.apex_warning
            else -> R.color.apex_success
        }

        val icon = ImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(20), dp(20))
            setImageResource(iconRes)
            setColorFilter(ContextCompat.getColor(context, tintColor))
        }
        val titleTv = TextView(this).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginStart = dp(10)
            }
            text = title
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
            textSize = 14f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }
        val sevPill = TextView(this).apply {
            text = severity.uppercase(Locale.US)
            textSize = 10f
            setPadding(dp(8), dp(2), dp(8), dp(2))
            setBackgroundResource(
                when (severity) {
                    "critical" -> R.drawable.bg_pill_error
                    "warning" -> R.drawable.bg_pill_warning
                    else -> R.drawable.bg_pill_green
                }
            )
            setTextColor(ContextCompat.getColor(context, tintColor))
        }
        topRow.addView(icon)
        topRow.addView(titleTv)
        topRow.addView(sevPill)

        if (!read) {
            val dot = View(this).apply {
                layoutParams = LinearLayout.LayoutParams(dp(8), dp(8)).apply { marginStart = dp(8) }
                setBackgroundResource(R.drawable.bg_btn_primary)
            }
            topRow.addView(dot)
        }
        card.addView(topRow)

        val bodyTv = TextView(this).apply {
            text = message
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
            textSize = 13f
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(8) }
        }
        card.addView(bodyTv)

        val metaTv = TextView(this).apply {
            text = ts
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
            textSize = 11f
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(6) }
        }
        card.addView(metaTv)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(10) }
        }

        val viewBtn = TextView(this).apply {
            text = "View System"
            textSize = 11f
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
            setBackgroundResource(R.drawable.bg_status_pill)
            setPadding(dp(10), dp(5), dp(10), dp(5))
            setOnClickListener {
                startActivity(Intent(context, LaptopHealthActivity::class.java).apply {
                    putExtra(NotificationHelper.EXTRA_FOCUS_CATEGORY, category)
                    putExtra(NotificationHelper.EXTRA_ALERT_TITLE, title)
                    putExtra(NotificationHelper.EXTRA_ALERT_MESSAGE, message)
                    putExtra(NotificationHelper.EXTRA_ALERT_TIME, ts)
                    putExtra(NotificationHelper.EXTRA_LAPTOP_NAME, store.loadConfig()?.laptopName ?: "APEX Laptop")
                })
            }
        }
        btnRow.addView(viewBtn)

        if (!read) {
            val markBtn = TextView(this).apply {
                text = "Mark Read"
                textSize = 11f
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
                setBackgroundResource(R.drawable.bg_status_pill)
                setPadding(dp(10), dp(5), dp(10), dp(5))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { marginStart = dp(8) }
                setOnClickListener {
                    store.markAlertRead(alertId)
                    uiScope.launch {
                        if (store.isPaired()) withContext(Dispatchers.IO) { client.markAlertsReadOnServer(listOf(alertId)) }
                        renderAlerts()
                        NavChrome.bindBottomNav(this@NotificationCentreActivity, NavTab.ALERTS)
                    }
                }
            }
            btnRow.addView(markBtn)
        }

        val clearBtn = TextView(this).apply {
            text = "Clear"
            textSize = 11f
            setTextColor(ContextCompat.getColor(context, R.color.apex_accent_soft))
            setBackgroundResource(R.drawable.bg_status_pill)
            setPadding(dp(10), dp(5), dp(10), dp(5))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginStart = dp(8) }
            setOnClickListener {
                store.removeAlert(alertId)
                uiScope.launch {
                    if (store.isPaired()) withContext(Dispatchers.IO) { client.clearAlertsOnServer(listOf(alertId)) }
                    renderAlerts()
                    NavChrome.bindBottomNav(this@NotificationCentreActivity, NavTab.ALERTS)
                }
            }
        }
        btnRow.addView(clearBtn)
        card.addView(btnRow)
        return card
    }

    override fun onConnectionStateChanged(state: ConnectionState, detail: String) = Unit
    override fun onCommandStatus(commandId: String, status: String, message: String) = Unit
    override fun onCommandResult(commandId: String, ok: Boolean, status: String, responseText: String, errorText: String?) = Unit
    override fun onConfirmationRequired(confirmId: String, commandId: String, action: String, level: Int, message: String) = Unit
    override fun onHealthAlert(alert: JSONObject) {
        renderAlerts()
        NavChrome.bindBottomNav(this, NavTab.ALERTS)
    }
}
