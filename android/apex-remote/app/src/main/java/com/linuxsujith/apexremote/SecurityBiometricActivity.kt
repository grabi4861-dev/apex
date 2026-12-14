package com.linuxsujith.apexremote

import android.content.Intent
import android.content.res.Configuration
import android.os.Bundle
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.linuxsujith.apexremote.databinding.ActivitySecurityBiometricBinding
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.security.BiometricCapabilityStatus
import com.linuxsujith.apexremote.storage.SecureConfigStore

class SecurityBiometricActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySecurityBiometricBinding
    private lateinit var store: SecureConfigStore

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivitySecurityBiometricBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)

        binding.btnBackSecurity.setOnClickListener { finish() }
        binding.btnThemeSecurity.setOnClickListener {
            val isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
            val next = if (isDark) "light" else "dark"
            store.setThemeMode(next)
            ApexRemoteApp.applyThemeMode(next)
        }

        binding.swSecBiometricLock.isChecked = store.isBiometricRequired()
        binding.swSecBiometricLock.setOnCheckedChangeListener { btn, checked ->
            if (checked == store.isBiometricRequired()) return@setOnCheckedChangeListener
            BiometricAuthHelper.authenticate(
                activity = this,
                title = if (checked) "Enable Biometric Lock" else "Disable Biometric Lock",
                subtitle = "Verify identity to update APEX Remote lock protection",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = {
                    store.setBiometricRequired(checked)
                    Toast.makeText(
                        this,
                        if (checked) "Biometric lock enabled." else "Biometric lock disabled.",
                        Toast.LENGTH_SHORT
                    ).show()
                },
                onFailure = { err ->
                    btn.isChecked = !checked
                    Toast.makeText(this, err, Toast.LENGTH_SHORT).show()
                }
            )
        }

        binding.swSecPowerConfirm.isChecked = store.isPowerConfirmRequired()
        binding.swSecPowerConfirm.setOnCheckedChangeListener { btn, checked ->
            if (checked == store.isPowerConfirmRequired()) return@setOnCheckedChangeListener
            BiometricAuthHelper.authenticate(
                activity = this,
                title = "Power Command Confirmation",
                subtitle = "Authenticate to modify Restart & Shutdown biometric protection",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = {
                    store.setPowerConfirmRequired(checked)
                    Toast.makeText(
                        this,
                        if (checked) "Power actions require biometric verification." else "Power confirmation updated.",
                        Toast.LENGTH_SHORT
                    ).show()
                },
                onFailure = { err ->
                    btn.isChecked = !checked
                    Toast.makeText(this, err, Toast.LENGTH_SHORT).show()
                }
            )
        }

        binding.swSecPinFallback.isChecked = store.isDeviceCredentialFallbackAllowed()
        binding.swSecPinFallback.setOnCheckedChangeListener { _, checked ->
            store.setDeviceCredentialFallbackAllowed(checked)
        }

        binding.btnManagePairedDeviceSec.setOnClickListener {
            startActivity(Intent(this, LaptopPairingActivity::class.java))
        }

        binding.btnSystemEnrollBioSec.setOnClickListener {
            runCatching { startActivity(BiometricAuthHelper.buildEnrollIntent()) }
        }
    }

    override fun onStart() {
        super.onStart()
        renderSecurityState()
    }

    private fun renderSecurityState() {
        val bioStatus = BiometricAuthHelper.getBiometricStatus(this, allowDeviceCredential = false)
        when (bioStatus) {
            BiometricCapabilityStatus.READY -> {
                binding.tvSecHeroTitle.text = "OS Biometric Active"
                binding.tvSecHeroDesc.text = "Authentication is handled natively by Android hardware security."
            }
            BiometricCapabilityStatus.NONE_ENROLLED -> {
                binding.tvSecHeroTitle.text = "No Fingerprint Enrolled"
                binding.tvSecHeroDesc.text = "Enroll a fingerprint in Android System Settings or use device PIN fallback."
            }
            else -> {
                binding.tvSecHeroTitle.text = "Device Lock Protection"
                binding.tvSecHeroDesc.text = "Hardware biometric unavailable; using Android Keystore + device credential."
            }
        }

        val cfg = store.loadConfig()
        if (cfg == null) {
            binding.tvSecAuthLaptopName.text = "No Laptop Paired"
            binding.tvSecAuthKeyPreview.text = "Key: Not paired"
            binding.tvSecSessionDetail.text = "TLS 1.3 · Android Keystore AES-256-GCM"
        } else {
            binding.tvSecAuthLaptopName.text = cfg.laptopName
            val pin = (cfg.spkiSha256.ifBlank { cfg.certSha256 }).uppercase()
            val preview = if (pin.length >= 12) "${pin.take(4)}...${pin.takeLast(4)}" else pin
            binding.tvSecAuthKeyPreview.text = "Pin: $preview"
            val mode = if (cfg.relayUrl.startsWith("wss://")) "TLS 1.3 + E2EE Relay" else "Pinned TLS 1.3 · Ed25519/P-256"
            binding.tvSecSessionDetail.text = mode
        }
    }
}
