package com.linuxsujith.apexremote

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivitySettingsBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.notifications.FcmBridge
import com.linuxsujith.apexremote.notifications.NotificationHelper
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.security.BiometricCapabilityStatus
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

class SettingsActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySettingsBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private val requestMicPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { refreshPermissionIndicators() }

    private val requestNotifPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { refreshPermissionIndicators() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivitySettingsBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        NavChrome.bindBottomNav(this, NavTab.SETTINGS)
        binding.btnBackSettings.setOnClickListener { finish() }

        refreshProfileCard()
        binding.btnEditProfileName.setOnClickListener { promptEditProfileName() }
        binding.btnOpenSecurityCenter.setOnClickListener {
            startActivity(Intent(this, SecurityBiometricActivity::class.java))
        }
        binding.btnOpenAlertsHistory.setOnClickListener {
            startActivity(Intent(this, NotificationCentreActivity::class.java))
        }

        binding.btnManagePairing.setOnClickListener {
            BiometricAuthHelper.authenticate(
                this,
                title = "Manage Paired Laptop",
                subtitle = "Verify identity before changing pairing settings",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = { startActivity(Intent(this, LaptopPairingActivity::class.java)) },
                onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
            )
        }
        binding.btnReconnectSettings.setOnClickListener {
            client.reconnectNow()
            Toast.makeText(this, "Reconnecting to laptop...", Toast.LENGTH_SHORT).show()
            refreshLaptopSummary()
        }
        binding.btnGrantMicPerm.setOnClickListener {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                requestMicPerm.launch(Manifest.permission.RECORD_AUDIO)
            } else {
                Toast.makeText(this, "Microphone permission is already granted.", Toast.LENGTH_SHORT).show()
            }
        }
        binding.btnOpenNotifChannels.setOnClickListener {
            if (!NotificationHelper.hasNotificationPermission(this) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                requestNotifPerm.launch(Manifest.permission.POST_NOTIFICATIONS)
            } else {
                startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
                    putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
                })
            }
        }

        binding.swVoiceAutoContinue.isChecked = store.isVoiceAutoContinue()
        binding.swVoiceAutoContinue.setOnCheckedChangeListener { _, checked -> store.setVoiceAutoContinue(checked) }

        binding.swTtsFeedback.isChecked = store.isTtsEnabled()
        binding.swTtsFeedback.setOnCheckedChangeListener { _, checked -> store.setTtsEnabled(checked) }

        binding.swCmdNotifs.isChecked = store.isCommandNotificationsEnabled()
        binding.swCmdNotifs.setOnCheckedChangeListener { _, checked -> store.setCommandNotificationsEnabled(checked) }

        binding.btnSavePrefs.setOnClickListener { savePrefs() }
        binding.btnUnpair.setOnClickListener { confirmUnpair() }

        // Theme selection
        binding.btnThemeDark.setOnClickListener { switchTheme("dark") }
        binding.btnThemeLight.setOnClickListener { switchTheme("light") }
        binding.btnThemeSystem.setOnClickListener { switchTheme("system") }
        updateThemeButtons()

        // Biometric security management
        binding.swBiometricLock.isChecked = store.isBiometricRequired()
        binding.swBiometricLock.setOnCheckedChangeListener { btn, checked ->
            if (checked == store.isBiometricRequired()) return@setOnCheckedChangeListener
            BiometricAuthHelper.authenticate(
                this,
                title = if (checked) "Enable Biometric Lock" else "Disable Biometric Lock",
                subtitle = "Authenticate to change APEX Remote lock protection",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = {
                    store.setBiometricRequired(checked)
                    Toast.makeText(this, if (checked) "Biometric lock enabled." else "Biometric lock disabled.", Toast.LENGTH_SHORT).show()
                },
                onFailure = { err ->
                    btn.isChecked = !checked
                    Toast.makeText(this, err, Toast.LENGTH_SHORT).show()
                }
            )
        }

        binding.swDevicePinFallback.isChecked = store.isDeviceCredentialFallbackAllowed()
        binding.swDevicePinFallback.setOnCheckedChangeListener { _, checked ->
            store.setDeviceCredentialFallbackAllowed(checked)
        }

        binding.btnManageSystemBiometrics.setOnClickListener {
            runCatching { startActivity(BiometricAuthHelper.buildEnrollIntent()) }
        }
    }

    private fun switchTheme(mode: String) {
        store.setThemeMode(mode)
        ApexRemoteApp.applyThemeMode(mode)
        updateThemeButtons()
    }

    private fun updateThemeButtons() {
        val active = store.getThemeMode()
        val activeBg = ContextCompat.getColor(this, R.color.apex_accent)
        val activeTxt = ContextCompat.getColor(this, R.color.apex_on_accent)
        val idleBg = ContextCompat.getColor(this, R.color.apex_surface_container_high)
        val idleTxt = ContextCompat.getColor(this, R.color.apex_on_surface)
        listOf(
            "dark" to binding.btnThemeDark,
            "light" to binding.btnThemeLight,
            "system" to binding.btnThemeSystem
        ).forEach { (key, btn) ->
            val sel = key == active
            btn.backgroundTintList = android.content.res.ColorStateList.valueOf(if (sel) activeBg else idleBg)
            btn.setTextColor(if (sel) activeTxt else idleTxt)
        }
    }

    override fun onStart() {
        super.onStart()
        refreshLaptopSummary()
        refreshPermissionIndicators()
        loadRemotePrefsAndFcm()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun refreshLaptopSummary() {
        val cfg = store.loadConfig()
        if (cfg == null) {
            binding.tvLaptopSummary.text = "No Laptop Paired"
            binding.tvConnStatus.text = "Status: Not Paired · Pair via Laptop Connection"
            binding.tvSecurityPin.text = "TLS Pin: Not paired"
        } else {
            binding.tvLaptopSummary.text = "${cfg.laptopName} (${cfg.host}:${cfg.httpsPort})"
            binding.tvConnStatus.text = "Status: ${client.connectionDetail} · Expires ${cfg.sessionExpiresAt}"
            binding.tvSecurityPin.text = "Device: ${cfg.deviceId} · TLS SHA-256: ${cfg.certSha256.take(24)}..."
        }
    }

    private fun refreshPermissionIndicators() {
        val micOk = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        binding.tvMicPermState.text = "Microphone Permission: ${if (micOk) "Granted" else "Not Granted"}"
        val notifOk = NotificationHelper.hasNotificationPermission(this)
        binding.tvNotifPermState.text = "Android Notifications: ${if (notifOk) "Enabled (10 channels)" else "Blocked / Denied"}"
        val bioSt = BiometricAuthHelper.getBiometricStatus(this, allowDeviceCredential = false)
        binding.tvBiometricHardwareStatus.text = when (bioSt) {
            BiometricCapabilityStatus.READY -> "Biometric Sensor: Enrolled & Active"
            BiometricCapabilityStatus.NONE_ENROLLED -> "Biometric Sensor: No Fingerprint Enrolled"
            BiometricCapabilityStatus.NO_HARDWARE -> "Biometric Sensor: Not Present (PIN Fallback)"
            else -> "Biometric Sensor: Temporarily Unavailable"
        }
    }

    private fun loadRemotePrefsAndFcm() {
        if (!store.isPaired()) {
            binding.tvFcmStatus.text = FcmBridge.getStatusDescription(this, null)
            return
        }
        uiScope.launch {
            val prefsRes = withContext(Dispatchers.IO) { client.fetchPreferences() }
            prefsRes.onSuccess { prefs ->
                binding.swMasterAlerts.isChecked = prefs.optBoolean("notifications_enabled", true)
                binding.swBatteryAlerts.isChecked = prefs.optBoolean("battery_alerts_enabled", true)
                binding.swTempAlerts.isChecked = prefs.optBoolean("temp_alerts_enabled", true)
                binding.swStorageAlerts.isChecked = prefs.optBoolean("storage_alerts_enabled", true)
                binding.swPerfAlerts.isChecked = prefs.optBoolean("perf_alerts_enabled", true)
                binding.swRestEnabled.isChecked = prefs.optBoolean("rest_reminder_enabled", true)
                binding.swQuietHours.isChecked = prefs.optBoolean("quiet_hours_enabled", false)
                binding.etBatteryLow.setText(prefs.optInt("battery_low_percent", 20).toString())
                binding.etTempWarn.setText(prefs.optDouble("temp_warning_c", 85.0).toInt().toString())
                binding.etStorageLow.setText(prefs.optDouble("storage_low_gb", 10.0).toInt().toString())
                binding.etRestMins.setText(prefs.optInt("rest_interval_minutes", 60).toString())
            }
            val fcmRes = withContext(Dispatchers.IO) { client.fetchFcmStatus() }
            binding.tvFcmStatus.text = FcmBridge.getStatusDescription(this@SettingsActivity, fcmRes.getOrNull())
        }
    }

    private fun savePrefs() {
        if (!store.isPaired()) {
            Toast.makeText(this, "Pair a laptop first.", Toast.LENGTH_SHORT).show()
            return
        }
        BiometricAuthHelper.authenticate(
            this,
            title = "Confirm Security & Alert Changes",
            subtitle = "Verify identity before updating laptop alert settings",
            allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
            onSuccess = { performSavePrefs() },
            onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
        )
    }

    private fun performSavePrefs() {
        val payload = JSONObject()
            .put("notifications_enabled", binding.swMasterAlerts.isChecked)
            .put("battery_alerts_enabled", binding.swBatteryAlerts.isChecked)
            .put("temp_alerts_enabled", binding.swTempAlerts.isChecked)
            .put("storage_alerts_enabled", binding.swStorageAlerts.isChecked)
            .put("perf_alerts_enabled", binding.swPerfAlerts.isChecked)
            .put("rest_reminder_enabled", binding.swRestEnabled.isChecked)
            .put("quiet_hours_enabled", binding.swQuietHours.isChecked)
            .put("battery_low_percent", binding.etBatteryLow.text.toString().toIntOrNull() ?: 20)
            .put("temp_warning_c", binding.etTempWarn.text.toString().toDoubleOrNull() ?: 85.0)
            .put("storage_low_gb", binding.etStorageLow.text.toString().toDoubleOrNull() ?: 10.0)
            .put("rest_interval_minutes", binding.etRestMins.text.toString().toIntOrNull() ?: 60)

        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.updatePreferences(payload) }
            res.onSuccess {
                Toast.makeText(this@SettingsActivity, "Laptop notification settings saved.", Toast.LENGTH_SHORT).show()
            }.onFailure { err ->
                Toast.makeText(this@SettingsActivity, "Failed to update settings: ${err.message}", Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun refreshProfileCard() {
        val raw = store.getUserDisplayName().trim().ifBlank { "APEX Operator" }
        binding.tvProfileName.text = raw
        val initials = raw.split(Regex("\\s+"))
            .filter { it.isNotBlank() }
            .take(2)
            .joinToString("") { it.take(1).uppercase() }
            .ifBlank { "AX" }
        binding.tvProfileInitials.text = initials
    }

    private fun promptEditProfileName() {
        val et = EditText(this).apply {
            setText(store.getUserDisplayName())
            hint = "Enter your display name"
        }
        AlertDialog.Builder(this)
            .setTitle("Edit Local Profile Name")
            .setView(et)
            .setPositiveButton("Save") { _, _ ->
                val clean = et.text?.toString()?.trim().orEmpty()
                if (clean.isNotBlank()) {
                    store.saveUserDisplayName(clean)
                    refreshProfileCard()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun confirmUnpair() {
        BiometricAuthHelper.authenticate(
            this,
            title = "Revoke Access & Unpair",
            subtitle = "Biometric verification required to revoke device access",
            allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
            onSuccess = {
                AlertDialog.Builder(this)
                    .setTitle("Unpair Laptop")
                    .setMessage("Revoke this device's access token from the laptop?")
                    .setPositiveButton("Unpair") { _, _ ->
                        uiScope.launch {
                            withContext(Dispatchers.IO) { client.unpairLaptop() }
                            refreshLaptopSummary()
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            },
            onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
        )
    }
}
