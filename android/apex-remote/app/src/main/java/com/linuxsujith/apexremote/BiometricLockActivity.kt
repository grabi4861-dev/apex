package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.View
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import com.linuxsujith.apexremote.databinding.ActivityBiometricLockBinding
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.security.BiometricCapabilityStatus
import com.linuxsujith.apexremote.storage.SecureConfigStore

class BiometricLockActivity : AppCompatActivity() {

    private lateinit var binding: ActivityBiometricLockBinding
    private lateinit var store: SecureConfigStore
    private var promptInFlight = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityBiometricLockBinding.inflate(layoutInflater)
        setContentView(binding.root)
        store = SecureConfigStore(this)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                // Prevent bypassing the biometric lock gate with the system Back button
                moveTaskToBack(true)
            }
        })

        binding.btnUnlockBiometric.setOnClickListener { triggerPrompt() }
        binding.btnOpenSystemBiometrics.setOnClickListener {
            runCatching { startActivity(BiometricAuthHelper.buildEnrollIntent()) }
        }
    }

    override fun onResume() {
        super.onResume()
        if (ApexRemoteApp.app(this).isSessionUnlocked) {
            proceedToNextScreen()
            return
        }
        evaluateCapabilityAndPrompt()
    }

    private fun evaluateCapabilityAndPrompt() {
        val bioOnlyStatus = BiometricAuthHelper.getBiometricStatus(this, allowDeviceCredential = false)
        val allowPin = store.isDeviceCredentialFallbackAllowed()
        val fullStatus = BiometricAuthHelper.getBiometricStatus(this, allowDeviceCredential = allowPin)

        when {
            bioOnlyStatus == BiometricCapabilityStatus.NONE_ENROLLED && !allowPin -> {
                binding.tvLockStatusTitle.text = "No Fingerprint Enrolled"
                binding.tvLockStatusMessage.text =
                    "Register a fingerprint in Android System Settings to unlock APEX Remote."
                binding.btnOpenSystemBiometrics.visibility = View.VISIBLE
            }
            fullStatus == BiometricCapabilityStatus.READY -> {
                binding.btnOpenSystemBiometrics.visibility =
                    if (bioOnlyStatus == BiometricCapabilityStatus.NONE_ENROLLED) View.VISIBLE else View.GONE
                if (!promptInFlight) triggerPrompt()
            }
            fullStatus == BiometricCapabilityStatus.NONE_ENROLLED -> {
                binding.tvLockStatusTitle.text = "Screen Lock Required"
                binding.tvLockStatusMessage.text =
                    "Configure a fingerprint or device lock PIN in Android Settings before accessing APEX Remote."
                binding.btnOpenSystemBiometrics.visibility = View.VISIBLE
            }
            else -> {
                binding.tvLockStatusTitle.text = "Biometric Hardware Unavailable"
                binding.tvLockStatusMessage.text =
                    "Biometric sensor unavailable. Enable device PIN fallback in Android Security Settings."
                binding.btnOpenSystemBiometrics.visibility = View.VISIBLE
            }
        }
    }

    private fun triggerPrompt() {
        if (promptInFlight) return
        promptInFlight = true
        val allowPin = store.isDeviceCredentialFallbackAllowed()
        BiometricAuthHelper.authenticate(
            activity = this,
            title = "Unlock APEX Remote",
            subtitle = "Confirm your identity to access your paired laptop",
            allowDeviceCredential = allowPin,
            onSuccess = {
                promptInFlight = false
                store.setBiometricSetupDone(true)
                ApexRemoteApp.app(this).isSessionUnlocked = true
                proceedToNextScreen()
            },
            onFailure = { err ->
                promptInFlight = false
                binding.tvLockStatusTitle.text = "Protected Content Locked"
                binding.tvLockStatusMessage.text = err
            },
            onNotEnrolled = {
                promptInFlight = false
                binding.tvLockStatusTitle.text = "Fingerprint Not Enrolled"
                binding.tvLockStatusMessage.text =
                    "No fingerprint is registered in Android Settings. Enroll one in System Settings to enable biometric lock."
                binding.btnOpenSystemBiometrics.visibility = View.VISIBLE
            }
        )
    }

    private fun proceedToNextScreen() {
        val nextIntent = when {
            !store.isOnboardingCompleted() -> Intent(this, AndroidOnboardingActivity::class.java)
            intent.getBooleanExtra(EXTRA_RETURN_TO_CALLER, false) -> {
                finish()
                return
            }
            else -> Intent(this, MainActivity::class.java)
        }
        startActivity(nextIntent)
        finish()
    }

    companion object {
        const val EXTRA_RETURN_TO_CALLER = "return_to_caller"
    }
}
