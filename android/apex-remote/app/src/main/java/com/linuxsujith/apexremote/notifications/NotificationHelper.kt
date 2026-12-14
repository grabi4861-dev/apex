package com.linuxsujith.apexremote.notifications

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.CommandHistoryActivity
import com.linuxsujith.apexremote.LaptopHealthActivity
import com.linuxsujith.apexremote.LaptopPairingActivity
import com.linuxsujith.apexremote.NotificationCentreActivity
import com.linuxsujith.apexremote.R
import com.linuxsujith.apexremote.WebcamSnapshotActivity
import com.linuxsujith.apexremote.storage.SecureConfigStore
import org.json.JSONObject

object NotificationHelper {
    const val CHANNEL_CRITICAL = "apex_critical_alerts"
    const val CHANNEL_BATTERY = "apex_battery_alerts"
    const val CHANNEL_TEMPERATURE = "apex_temperature_alerts"
    const val CHANNEL_STORAGE = "apex_storage_alerts"
    const val CHANNEL_PERFORMANCE = "apex_performance_alerts"
    const val CHANNEL_BREAK = "apex_break_reminders"
    const val CHANNEL_COMMANDS = "apex_command_results"
    const val CHANNEL_CONNECTION = "apex_device_connection"
    const val CHANNEL_CAMERA = "apex_camera_events"
    const val CHANNEL_SECURITY = "apex_security_alerts"

    const val EXTRA_FOCUS_CATEGORY = "extra_focus_category"
    const val EXTRA_ALERT_ID = "extra_alert_id"
    const val EXTRA_ALERT_TITLE = "extra_alert_title"
    const val EXTRA_ALERT_MESSAGE = "extra_alert_message"
    const val EXTRA_ALERT_TIME = "extra_alert_time"
    const val EXTRA_LAPTOP_NAME = "extra_laptop_name"

    fun ensureChannels(context: Context) {
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        val critical = NotificationChannel(
            CHANNEL_CRITICAL,
            "APEX Critical Alerts",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Urgent battery, overheating, or system emergencies from your APEX laptop."
            enableLights(true)
            lightColor = Color.parseColor("#FF303B")
            enableVibration(true)
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        }

        val battery = NotificationChannel(
            CHANNEL_BATTERY,
            "APEX Battery",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Laptop battery low and charging notifications."
            enableLights(true)
            lightColor = Color.parseColor("#FFB547")
            enableVibration(true)
        }

        val temperature = NotificationChannel(
            CHANNEL_TEMPERATURE,
            "APEX Temperature",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Elevated CPU and thermal sensor alerts."
            enableLights(true)
            lightColor = Color.parseColor("#FF5252")
            enableVibration(true)
        }

        val storage = NotificationChannel(
            CHANNEL_STORAGE,
            "APEX Storage",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "Low disk space and filesystem alerts."
        }

        val performance = NotificationChannel(
            CHANNEL_PERFORMANCE,
            "APEX Performance",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "High RAM and sustained CPU usage alerts."
        }

        val rest = NotificationChannel(
            CHANNEL_BREAK,
            "APEX Break Reminders",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "Configurable active-session break reminders from your APEX laptop."
        }

        val commands = NotificationChannel(
            CHANNEL_COMMANDS,
            "APEX Command Results",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "Voice command execution results completed on your APEX laptop."
        }

        val connection = NotificationChannel(
            CHANNEL_CONNECTION,
            "APEX Device Connection",
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = "Laptop connected, disconnected, and pairing status updates."
        }

        val camera = NotificationChannel(
            CHANNEL_CAMERA,
            "APEX Live Camera",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Notifications when live laptop camera streaming starts or stops."
            enableVibration(true)
        }

        val security = NotificationChannel(
            CHANNEL_SECURITY,
            "APEX Security Alerts",
            NotificationManager.IMPORTANCE_HIGH
        ).apply {
            description = "Important security, revocation, and biometric access alerts."
            enableVibration(true)
        }

        nm.createNotificationChannels(
            listOf(critical, battery, temperature, storage, performance, rest, commands, connection, camera, security)
        )
    }

    fun channelForAlert(category: String, severity: String): String {
        val cat = category.lowercase()
        val sev = severity.lowercase()
        if (sev == "critical" && cat !in setOf("command", "rest")) {
            return CHANNEL_CRITICAL
        }
        return when (cat) {
            "battery" -> CHANNEL_BATTERY
            "temperature" -> CHANNEL_TEMPERATURE
            "storage" -> CHANNEL_STORAGE
            "memory", "cpu" -> CHANNEL_PERFORMANCE
            "rest" -> CHANNEL_BREAK
            "command" -> CHANNEL_COMMANDS
            "connection", "pairing" -> CHANNEL_CONNECTION
            "camera" -> CHANNEL_CAMERA
            "security" -> CHANNEL_SECURITY
            else -> CHANNEL_CRITICAL
        }
    }

    fun hasNotificationPermission(context: Context): Boolean {
        val runtimeGranted = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
        } else {
            true
        }
        return runtimeGranted && NotificationManagerCompat.from(context).areNotificationsEnabled()
    }

    fun showHealthAlert(context: Context, store: SecureConfigStore, alert: JSONObject) {
        ensureChannels(context)
        val alertId = alert.optString("alert_id", "alt_${System.currentTimeMillis()}")
        if (alertId.isNotBlank() && store.hasSeenAlert(alertId)) {
            return
        }
        store.recordAlertInHistory(alert)
        if (!hasNotificationPermission(context)) return

        val category = alert.optString("category", "battery").lowercase()
        val severity = alert.optString("severity", "warning").lowercase()
        val channelId = channelForAlert(category, severity)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val ch = nm.getNotificationChannel(channelId)
        if (ch != null && ch.importance == NotificationManager.IMPORTANCE_NONE) {
            return
        }

        val title = alert.optString("title", "APEX Laptop Alert")
        val message = alert.optString("message", "Check your APEX laptop status.")
        val createdAt = alert.optString("created_at", "")
        val laptopName = store.loadConfig()?.laptopName ?: alert.optString("laptop_name", "APEX Laptop")

        val tapIntent = buildTargetIntent(
            context = context,
            category = category,
            alertId = alertId,
            title = title,
            message = message,
            createdAt = createdAt,
            laptopName = laptopName
        )

        val reqCode = alertId.hashCode()
        val pendingIntent = PendingIntent.getActivity(
            context,
            reqCode,
            tapIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val prio = when (channelId) {
            CHANNEL_CRITICAL, CHANNEL_BATTERY, CHANNEL_TEMPERATURE -> NotificationCompat.PRIORITY_HIGH
            else -> NotificationCompat.PRIORITY_DEFAULT
        }

        val builder = NotificationCompat.Builder(context, channelId)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(message)
            .setSubText(laptopName)
            .setStyle(NotificationCompat.BigTextStyle().bigText("$message\nDevice: $laptopName"))
            .setPriority(prio)
            .setCategory(if (severity == "critical") NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_STATUS)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)

        if (category == "rest") {
            val snoozeIntent = Intent(context, NotificationActionReceiver::class.java).apply {
                action = NotificationActionReceiver.ACTION_SNOOZE_REST
                putExtra(NotificationActionReceiver.EXTRA_NOTIF_ID, reqCode)
            }
            val snoozePi = PendingIntent.getBroadcast(
                context,
                reqCode + 1,
                snoozeIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            builder.addAction(0, "Snooze 15m", snoozePi)
        } else if (category != "command") {
            builder.addAction(0, "Open Health", pendingIntent)
        }

        NotificationManagerCompat.from(context).notify(reqCode, builder.build())
    }

    fun showCommandResultNotification(
        context: Context,
        store: SecureConfigStore,
        commandId: String,
        commandText: String,
        ok: Boolean,
        responseText: String
    ) {
        if (!store.isCommandNotificationsEnabled()) return
        ensureChannels(context)
        if (!hasNotificationPermission(context)) return

        val laptopName = store.loadConfig()?.laptopName ?: "APEX Laptop"
        val title = if (ok) "APEX Command Completed" else "APEX Command Attention"
        val body = "\"$commandText\" → $responseText"

        val intent = Intent(context, CommandHistoryActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_ALERT_ID, commandId)
            putExtra(EXTRA_ALERT_TITLE, title)
            putExtra(EXTRA_ALERT_MESSAGE, body)
            putExtra(EXTRA_LAPTOP_NAME, laptopName)
        }
        val pi = PendingIntent.getActivity(
            context,
            commandId.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notif = NotificationCompat.Builder(context, CHANNEL_COMMANDS)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setSubText(laptopName)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()

        NotificationManagerCompat.from(context).notify(commandId.hashCode(), notif)
    }

    fun showConnectionEvent(
        context: Context,
        store: SecureConfigStore,
        connected: Boolean,
        laptopName: String,
        detail: String
    ) {
        if (!store.isConnectionNotificationsEnabled()) return
        ensureChannels(context)
        val title = if (connected) "APEX Laptop Connected" else "APEX Laptop Disconnected"
        val body = if (connected) "$laptopName is online ($detail)." else "$laptopName disconnected ($detail)."
        val alertId = "conn_${if (connected) "on" else "off"}_${System.currentTimeMillis() / 10_000L}"
        val alertObj = JSONObject()
            .put("alert_id", alertId)
            .put("category", "connection")
            .put("severity", if (connected) "info" else "warning")
            .put("title", title)
            .put("message", body)
            .put("laptop_name", laptopName)
            .put("created_at", java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date()))
        store.recordAlertInHistory(alertObj)
        if (!hasNotificationPermission(context)) return

        val intent = Intent(context, LaptopPairingActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pi = PendingIntent.getActivity(
            context,
            alertId.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notif = NotificationCompat.Builder(context, CHANNEL_CONNECTION)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setSubText(laptopName)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        NotificationManagerCompat.from(context).notify(alertId.hashCode(), notif)
    }

    fun showCameraEvent(
        context: Context,
        store: SecureConfigStore,
        active: Boolean,
        cameraName: String
    ) {
        if (!store.isCameraNotificationsEnabled()) return
        ensureChannels(context)
        val laptopName = store.loadConfig()?.laptopName ?: "APEX Laptop"
        val title = if (active) "Laptop Camera Streaming Started" else "Laptop Camera Streaming Stopped"
        val body = if (active) "$cameraName on $laptopName is live streaming." else "$cameraName on $laptopName stopped and released."
        val alertId = "cam_${if (active) "start" else "stop"}_${System.currentTimeMillis() / 3_000L}"
        val alertObj = JSONObject()
            .put("alert_id", alertId)
            .put("category", "camera")
            .put("severity", if (active) "warning" else "info")
            .put("title", title)
            .put("message", body)
            .put("laptop_name", laptopName)
            .put("created_at", java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.getDefault()).format(java.util.Date()))
        store.recordAlertInHistory(alertObj)
        if (!hasNotificationPermission(context)) return

        val intent = Intent(context, WebcamSnapshotActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pi = PendingIntent.getActivity(
            context,
            alertId.hashCode(),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notif = NotificationCompat.Builder(context, CHANNEL_CAMERA)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setSubText(laptopName)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .setContentIntent(pi)
            .build()
        NotificationManagerCompat.from(context).notify(alertId.hashCode(), notif)
    }

    private fun buildTargetIntent(
        context: Context,
        category: String,
        alertId: String,
        title: String,
        message: String,
        createdAt: String,
        laptopName: String
    ): Intent {
        val targetCls = when (category) {
            "battery", "temperature", "storage", "memory", "cpu", "system_test" -> LaptopHealthActivity::class.java
            "command" -> CommandHistoryActivity::class.java
            "camera" -> WebcamSnapshotActivity::class.java
            "connection", "pairing" -> LaptopPairingActivity::class.java
            else -> NotificationCentreActivity::class.java
        }
        return Intent(context, targetCls).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_FOCUS_CATEGORY, category)
            putExtra(EXTRA_ALERT_ID, alertId)
            putExtra(EXTRA_ALERT_TITLE, title)
            putExtra(EXTRA_ALERT_MESSAGE, message)
            putExtra(EXTRA_ALERT_TIME, createdAt)
            putExtra(EXTRA_LAPTOP_NAME, laptopName)
        }
    }
}
