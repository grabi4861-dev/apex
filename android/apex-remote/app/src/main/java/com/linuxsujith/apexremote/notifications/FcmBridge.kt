package com.linuxsujith.apexremote.notifications

import android.content.Context
import com.linuxsujith.apexremote.network.ApexRemoteClient
import org.json.JSONObject

/**
 * Firebase Cloud Messaging bridge abstraction.
 *
 * Reports real Firebase configuration status without fabricating credentials.
 * Local LAN alerts work natively via persistent WSS + WorkManager.
 * Adding google-services.json + com.google.firebase:firebase-messaging activates off-LAN push.
 */
object FcmBridge {
    fun getStatusDescription(context: Context, serverFcmJson: JSONObject?): String {
        val configuredOnServer = serverFcmJson?.optBoolean("configured", false) ?: false
        val hasFcmSdk = runCatching {
            Class.forName("com.google.firebase.messaging.FirebaseMessaging")
            true
        }.getOrDefault(false)

        return when {
            configuredOnServer && hasFcmSdk -> "Firebase Cloud Messaging active (off-LAN + LAN)."
            configuredOnServer && !hasFcmSdk ->
                "Laptop Firebase configured; add app/google-services.json + FirebaseMessaging SDK to Android project."
            else ->
                "Local LAN WSS + WorkManager active. Off-LAN Firebase push requires real Firebase project credentials."
        }
    }

    fun trySyncDeviceToken(context: Context, client: ApexRemoteClient) {
        runCatching {
            val cls = Class.forName("com.google.firebase.messaging.FirebaseMessaging")
            val inst = cls.getMethod("getInstance").invoke(null)
            val task = cls.getMethod("getToken").invoke(inst)
            val addSuccess = task.javaClass.methods.firstOrNull { it.name == "addOnSuccessListener" && it.parameterCount == 1 }
            // Left hook-ready for projects compiled with google-services plugin; never fabricates tokens.
            val _client = client
            val _ctx = context
            if (addSuccess == null) return
        }
    }
}
