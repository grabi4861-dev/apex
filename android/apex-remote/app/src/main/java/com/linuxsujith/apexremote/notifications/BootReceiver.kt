package com.linuxsujith.apexremote.notifications

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            NotificationHelper.ensureChannels(context)
            HealthSyncWorker.schedule(context)
            HealthSyncWorker.syncNow(context)
        }
    }
}
