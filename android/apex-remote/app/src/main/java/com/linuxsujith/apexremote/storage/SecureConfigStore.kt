package com.linuxsujith.apexremote.storage

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class PairedLaptopConfig(
    val host: String,
    val hosts: List<String> = listOf(host),
    val httpsPort: Int,
    val wssPort: Int,
    val laptopId: String,
    val laptopName: String,
    val certSha256: String,
    val deviceId: String,
    val authToken: String,
    val sessionExpiresAt: String,
    val relayUrl: String = "",
    val spkiSha256: String = "",
    val laptopE2eePub: String = ""
)

class SecureConfigStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("apex_remote_secure_v1", Context.MODE_PRIVATE)

    companion object {
        private const val KEY_ALIAS = "apex_remote_token_aes_v1"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
    }

    private fun getOrCreateKey(): SecretKey {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = ks.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val iv = cipher.iv
        val ct = cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(ct, Base64.NO_WRAP)
    }

    private fun decrypt(encoded: String): String {
        val parts = encoded.split(":", limit = 2)
        if (parts.size != 2) return ""
        val iv = Base64.decode(parts[0], Base64.NO_WRAP)
        val ct = Base64.decode(parts[1], Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
        return String(cipher.doFinal(ct), Charsets.UTF_8)
    }

    fun isPaired(): Boolean = loadConfig() != null

    fun saveConfig(cfg: PairedLaptopConfig) {
        val encToken = encrypt(cfg.authToken)
        val hostsArr = JSONArray().apply {
            val unique = (listOf(cfg.host) + cfg.hosts).map { it.trim() }.filter { it.isNotBlank() }.distinct()
            unique.forEach { put(it) }
        }
        prefs.edit()
            .putString("host", cfg.host)
            .putString("hosts_json", hostsArr.toString())
            .putInt("https_port", cfg.httpsPort)
            .putInt("wss_port", cfg.wssPort)
            .putString("laptop_id", cfg.laptopId)
            .putString("laptop_name", cfg.laptopName)
            .putString("cert_sha256", cfg.certSha256)
            .putString("spki_sha256", cfg.spkiSha256)
            .putString("laptop_e2ee_pub", cfg.laptopE2eePub)
            .putString("device_id", cfg.deviceId)
            .putString("auth_token_enc", encToken)
            .putString("session_expires_at", cfg.sessionExpiresAt)
            .putString("relay_url", cfg.relayUrl)
            .apply()
    }

    fun getOrCreateDeviceE2eeKeyPair(): Pair<String, String> {
        val encPriv = prefs.getString("device_e2ee_priv_enc", null)
        val pubB64 = prefs.getString("device_e2ee_pub", null)
        if (!encPriv.isNullOrBlank() && !pubB64.isNullOrBlank()) {
            val decPriv = runCatching { decrypt(encPriv) }.getOrDefault("")
            if (decPriv.isNotBlank()) return decPriv to pubB64
        }
        val (privB64, newPubB64) = com.linuxsujith.apexremote.network.EndToEndCrypto.generateKeyPairBase64()
        prefs.edit()
            .putString("device_e2ee_priv_enc", encrypt(privB64))
            .putString("device_e2ee_pub", newPubB64)
            .apply()
        return privB64 to newPubB64
    }

    fun updateHostAndPorts(host: String, httpsPort: Int, wssPort: Int, hosts: List<String> = emptyList()) {
        val existing = loadConfig()
        val merged = (listOf(host) + hosts + (existing?.hosts ?: emptyList()))
            .map { it.trim() }
            .filter { it.isNotBlank() }
            .distinct()
        val arr = JSONArray().apply { merged.forEach { put(it) } }
        prefs.edit()
            .putString("host", host)
            .putString("hosts_json", arr.toString())
            .putInt("https_port", httpsPort)
            .putInt("wss_port", wssPort)
            .apply()
    }

    fun saveDistro(distro: String) {
        if (distro.isNotBlank()) {
            prefs.edit().putString("laptop_distro", distro).apply()
        }
    }

    fun getDistro(): String = prefs.getString("laptop_distro", "") ?: ""

    fun loadConfig(): PairedLaptopConfig? {
        val host = prefs.getString("host", null) ?: return null
        val deviceId = prefs.getString("device_id", null) ?: return null
        val encTok = prefs.getString("auth_token_enc", null) ?: return null
        val cert = prefs.getString("cert_sha256", null) ?: return null
        val tok = runCatching { decrypt(encTok) }.getOrDefault("")
        if (tok.isBlank()) return null

        val hostsList = mutableListOf<String>()
        val hRaw = prefs.getString("hosts_json", null)
        if (!hRaw.isNullOrBlank()) {
            runCatching {
                val arr = JSONArray(hRaw)
                for (i in 0 until arr.length()) {
                    val item = arr.optString(i).trim()
                    if (item.isNotBlank()) hostsList.add(item)
                }
            }
        }
        if (host !in hostsList) hostsList.add(0, host)

        return PairedLaptopConfig(
            host = host,
            hosts = hostsList,
            httpsPort = prefs.getInt("https_port", 8765),
            wssPort = prefs.getInt("wss_port", 8766),
            laptopId = prefs.getString("laptop_id", "") ?: "",
            laptopName = prefs.getString("laptop_name", "APEX Laptop") ?: "APEX Laptop",
            certSha256 = cert,
            deviceId = deviceId,
            authToken = tok,
            sessionExpiresAt = prefs.getString("session_expires_at", "") ?: "",
            relayUrl = prefs.getString("relay_url", "") ?: "",
            spkiSha256 = prefs.getString("spki_sha256", "") ?: "",
            laptopE2eePub = prefs.getString("laptop_e2ee_pub", "") ?: ""
        )
    }

    fun clearPairing() {
        prefs.edit()
            .remove("host")
            .remove("hosts_json")
            .remove("https_port")
            .remove("wss_port")
            .remove("laptop_id")
            .remove("laptop_name")
            .remove("cert_sha256")
            .remove("spki_sha256")
            .remove("laptop_e2ee_pub")
            .remove("device_id")
            .remove("auth_token_enc")
            .remove("session_expires_at")
            .remove("relay_url")
            .remove("laptop_distro")
            .remove("cached_health_json")
            .remove("last_sync_at")
            .remove("last_connected_at")
            .apply()
    }

    fun saveLastHealth(health: JSONObject, syncTimeLabel: String) {
        prefs.edit()
            .putString("cached_health_json", health.toString())
            .putString("last_sync_at", syncTimeLabel)
            .apply()
    }

    fun getLastHealth(): JSONObject? {
        val raw = prefs.getString("cached_health_json", null) ?: return null
        return runCatching { JSONObject(raw) }.getOrNull()
    }

    fun getLastSyncAt(): String = prefs.getString("last_sync_at", "") ?: ""

    fun saveLastConnectedAt(label: String) {
        if (label.isNotBlank()) {
            prefs.edit().putString("last_connected_at", label).apply()
        }
    }

    fun getLastConnectedAt(): String = prefs.getString("last_connected_at", "") ?: ""

    fun hasSeenAlert(alertId: String): Boolean {
        val seen = prefs.getStringSet("seen_alerts", emptySet()) ?: emptySet()
        return alertId in seen
    }

    fun recordAlertInHistory(alert: JSONObject) {
        val alertId = alert.optString("alert_id", "")
        if (alertId.isNotBlank()) {
            val seen = (prefs.getStringSet("seen_alerts", emptySet()) ?: emptySet()).toMutableSet()
            seen.add(alertId)
            val trimmed = seen.toList().takeLast(200).toSet()
            prefs.edit().putStringSet("seen_alerts", trimmed).apply()
        }
        val histRaw = prefs.getString("alert_history_json", "[]") ?: "[]"
        val arr = runCatching { JSONArray(histRaw) }.getOrElse { JSONArray() }
        val updated = JSONArray()
        updated.put(alert)
        for (i in 0 until minOf(arr.length(), 49)) {
            val prev = arr.optJSONObject(i) ?: continue
            if (prev.optString("alert_id") != alertId) {
                updated.put(prev)
            }
        }
        prefs.edit().putString("alert_history_json", updated.toString()).apply()
    }

    fun mergeServerAlerts(serverAlerts: JSONArray) {
        val current = getAlertHistory().associateBy { it.optString("alert_id") }.toMutableMap()
        val ordered = JSONArray()
        for (i in 0 until serverAlerts.length()) {
            val obj = serverAlerts.optJSONObject(i) ?: continue
            ordered.put(obj)
            current.remove(obj.optString("alert_id"))
        }
        for ((_, leftover) in current) {
            if (ordered.length() >= 60) break
            ordered.put(leftover)
        }
        prefs.edit().putString("alert_history_json", ordered.toString()).apply()
    }

    fun markAlertRead(alertId: String?) {
        val arr = runCatching { JSONArray(prefs.getString("alert_history_json", "[]") ?: "[]") }.getOrElse { return }
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            if (alertId == null || item.optString("alert_id") == alertId) {
                item.put("acknowledged", true)
            }
        }
        prefs.edit().putString("alert_history_json", arr.toString()).apply()
    }

    fun removeAlert(alertId: String?) {
        if (alertId == null) {
            prefs.edit().putString("alert_history_json", "[]").apply()
            return
        }
        val arr = runCatching { JSONArray(prefs.getString("alert_history_json", "[]") ?: "[]") }.getOrElse { return }
        val kept = JSONArray()
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            if (item.optString("alert_id") != alertId) kept.put(item)
        }
        prefs.edit().putString("alert_history_json", kept.toString()).apply()
    }

    fun getAlertHistory(): List<JSONObject> {
        val raw = prefs.getString("alert_history_json", "[]") ?: "[]"
        val arr = runCatching { JSONArray(raw) }.getOrElse { return emptyList() }
        val list = mutableListOf<JSONObject>()
        for (i in 0 until arr.length()) {
            arr.optJSONObject(i)?.let { list.add(it) }
        }
        return list
    }

    fun getUnreadAlertCount(): Int = getAlertHistory().count { !it.optBoolean("acknowledged", false) }

    fun recordCommand(
        commandId: String,
        commandText: String,
        status: String,
        resultText: String,
        createdAt: String,
        durationMs: Long
    ) {
        val raw = prefs.getString("command_history_json", "[]") ?: "[]"
        val arr = runCatching { JSONArray(raw) }.getOrElse { JSONArray() }
        val entry = JSONObject()
            .put("command_id", commandId)
            .put("command_text", commandText)
            .put("status", status)
            .put("result_text", resultText)
            .put("created_at", createdAt)
            .put("duration_ms", durationMs)
        val out = JSONArray()
        out.put(entry)
        for (i in 0 until minOf(arr.length(), 49)) {
            val prev = arr.optJSONObject(i) ?: continue
            if (prev.optString("command_id") != commandId) out.put(prev)
        }
        prefs.edit().putString("command_history_json", out.toString()).apply()
    }

    fun mergeServerCommands(arr: JSONArray) {
        if (arr.length() > 0) {
            prefs.edit().putString("command_history_json", arr.toString()).apply()
        }
    }

    fun getCommandHistory(): List<JSONObject> {
        val raw = prefs.getString("command_history_json", "[]") ?: "[]"
        val arr = runCatching { JSONArray(raw) }.getOrElse { return emptyList() }
        val list = mutableListOf<JSONObject>()
        for (i in 0 until arr.length()) {
            arr.optJSONObject(i)?.let { list.add(it) }
        }
        return list
    }

    fun isVoiceAutoContinue(): Boolean = prefs.getBoolean("voice_auto_continue", false)
    fun setVoiceAutoContinue(enabled: Boolean) = prefs.edit().putBoolean("voice_auto_continue", enabled).apply()
    fun isTtsEnabled(): Boolean = prefs.getBoolean("voice_tts_enabled", true)
    fun setTtsEnabled(enabled: Boolean) = prefs.edit().putBoolean("voice_tts_enabled", enabled).apply()
    fun isCommandNotificationsEnabled(): Boolean = prefs.getBoolean("cmd_notifs_enabled", true)
    fun setCommandNotificationsEnabled(enabled: Boolean) = prefs.edit().putBoolean("cmd_notifs_enabled", enabled).apply()
    fun isConnectionNotificationsEnabled(): Boolean = prefs.getBoolean("conn_notifs_enabled", true)
    fun setConnectionNotificationsEnabled(enabled: Boolean) = prefs.edit().putBoolean("conn_notifs_enabled", enabled).apply()
    fun isCameraNotificationsEnabled(): Boolean = prefs.getBoolean("cam_notifs_enabled", true)
    fun setCameraNotificationsEnabled(enabled: Boolean) = prefs.edit().putBoolean("cam_notifs_enabled", enabled).apply()
    fun isSecurityNotificationsEnabled(): Boolean = prefs.getBoolean("sec_notifs_enabled", true)
    fun setSecurityNotificationsEnabled(enabled: Boolean) = prefs.edit().putBoolean("sec_notifs_enabled", enabled).apply()

    fun isBiometricRequired(): Boolean = prefs.getBoolean("biometric_required", true)
    fun setBiometricRequired(enabled: Boolean) = prefs.edit().putBoolean("biometric_required", enabled).apply()

    fun isPowerConfirmRequired(): Boolean = prefs.getBoolean("power_confirm_biometric", true)
    fun setPowerConfirmRequired(enabled: Boolean) = prefs.edit().putBoolean("power_confirm_biometric", enabled).apply()

    fun isBiometricSetupDone(): Boolean = prefs.getBoolean("biometric_setup_done", false)
    fun setBiometricSetupDone(done: Boolean) = prefs.edit().putBoolean("biometric_setup_done", done).apply()

    fun isDeviceCredentialFallbackAllowed(): Boolean = prefs.getBoolean("biometric_pin_fallback", true)
    fun setDeviceCredentialFallbackAllowed(allowed: Boolean) = prefs.edit().putBoolean("biometric_pin_fallback", allowed).apply()

    fun getThemeMode(): String = prefs.getString("theme_mode", "dark") ?: "dark"
    fun setThemeMode(mode: String) = prefs.edit().putString("theme_mode", mode).apply()

    fun isOnboardingCompleted(): Boolean = prefs.getBoolean("onboarding_completed", false) || isPaired()
    fun setOnboardingCompleted(done: Boolean) = prefs.edit().putBoolean("onboarding_completed", done).apply()

    fun saveUserDisplayName(name: String) {
        val clean = name.trim().take(48)
        if (clean.isNotBlank()) prefs.edit().putString("user_display_name", clean).apply()
    }
    fun getUserDisplayName(): String = prefs.getString("user_display_name", "") ?: ""

    fun saveWolInfo(mac: String, broadcastIp: String, supported: Boolean, enabled: Boolean, note: String) {
        prefs.edit()
            .putString("wol_mac", mac)
            .putString("wol_broadcast", broadcastIp)
            .putBoolean("wol_supported", supported)
            .putBoolean("wol_enabled", enabled)
            .putString("wol_note", note)
            .apply()
    }

    fun getWolMac(): String = prefs.getString("wol_mac", "") ?: ""
    fun getWolBroadcast(): String = prefs.getString("wol_broadcast", "255.255.255.255") ?: "255.255.255.255"
    fun isWolSupported(): Boolean = prefs.getBoolean("wol_supported", false)
    fun isWolEnabled(): Boolean = prefs.getBoolean("wol_enabled", false)
    fun getWolNote(): String = prefs.getString("wol_note", "") ?: ""
}
