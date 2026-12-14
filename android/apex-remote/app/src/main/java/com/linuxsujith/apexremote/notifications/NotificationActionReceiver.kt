package com.linuxsujith.apexremote.notifications

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import com.linuxsujith.apexremote.ApexRemoteApp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject

class NotificationActionReceiver : BroadcastReceiver() {
    companion object {
        const val ACTION_SNOOZE_REST = "com.linuxsujith.apexremote.ACTION_SNOOZE_REST"
        const val EXTRA_NOTIF_ID = "extra_notif_id"
    }

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_SNOOZE_REST) return
        val notifId = intent.getIntExtra(EXTRA_NOTIF_ID, 0)
        if (notifId != 0) {
            NotificationManagerCompat.from(context).cancel(notifId)
        }
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            runCatching {
                ApexRemoteApp.client(context).updatePreferences(
                    JSONObject().put("snooze_rest_minutes", 15)
                )
            }
            pending.finish()
        }
    }
}
