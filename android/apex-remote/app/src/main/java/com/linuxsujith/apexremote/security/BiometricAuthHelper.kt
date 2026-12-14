package com.linuxsujith.apexremote.security

import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

enum class BiometricCapabilityStatus {
    READY,
    NONE_ENROLLED,
    NO_HARDWARE,
    HARDWARE_UNAVAILABLE,
    SECURITY_UPDATE_REQUIRED
}

object BiometricAuthHelper {

    fun getBiometricStatus(context: Context, allowDeviceCredential: Boolean = false): BiometricCapabilityStatus {
        val mgr = BiometricManager.from(context)
        val authenticators = if (allowDeviceCredential) {
            BiometricManager.Authenticators.BIOMETRIC_STRONG or
                BiometricManager.Authenticators.BIOMETRIC_WEAK or
                BiometricManager.Authenticators.DEVICE_CREDENTIAL
        } else {
            BiometricManager.Authenticators.BIOMETRIC_STRONG or
                BiometricManager.Authenticators.BIOMETRIC_WEAK
        }
        return when (mgr.canAuthenticate(authenticators)) {
            BiometricManager.BIOMETRIC_SUCCESS -> BiometricCapabilityStatus.READY
            BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED -> BiometricCapabilityStatus.NONE_ENROLLED
            BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE -> BiometricCapabilityStatus.NO_HARDWARE
            BiometricManager.BIOMETRIC_ERROR_SECURITY_UPDATE_REQUIRED -> BiometricCapabilityStatus.SECURITY_UPDATE_REQUIRED
            else -> BiometricCapabilityStatus.HARDWARE_UNAVAILABLE
        }
    }

    fun canAuthenticate(activity: FragmentActivity, allowDeviceCredential: Boolean = true): Boolean {
        return getBiometricStatus(activity, allowDeviceCredential = allowDeviceCredential) == BiometricCapabilityStatus.READY
    }

    fun buildEnrollIntent(): Intent {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Intent(Settings.ACTION_BIOMETRIC_ENROLL).apply {
                putExtra(
                    Settings.EXTRA_BIOMETRIC_AUTHENTICATORS_ALLOWED,
                    BiometricManager.Authenticators.BIOMETRIC_STRONG or
                        BiometricManager.Authenticators.BIOMETRIC_WEAK
                )
            }
        } else {
            Intent(Settings.ACTION_SECURITY_SETTINGS)
        }
    }

    fun authenticate(
        activity: FragmentActivity,
        title: String,
        subtitle: String,
        allowDeviceCredential: Boolean = true,
        onSuccess: () -> Unit,
        onFailure: (String) -> Unit,
        onNotEnrolled: (() -> Unit)? = null
    ) {
        val bioStatus = getBiometricStatus(activity, allowDeviceCredential = false)
        val credStatus = getBiometricStatus(activity, allowDeviceCredential = true)

        if (bioStatus == BiometricCapabilityStatus.NONE_ENROLLED && !allowDeviceCredential) {
            onNotEnrolled?.invoke() ?: onFailure("No fingerprint or biometric is enrolled in Android Settings.")
            return
        }
        if (credStatus != BiometricCapabilityStatus.READY) {
            if (bioStatus == BiometricCapabilityStatus.NONE_ENROLLED) {
                onNotEnrolled?.invoke() ?: onFailure("No fingerprint or device lock is configured in Android Settings.")
            } else {
                onFailure("Biometric or device credential authentication is unavailable on this device.")
            }
            return
        }

        val executor = ContextCompat.getMainExecutor(activity)
        val prompt = BiometricPrompt(
            activity,
            executor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    super.onAuthenticationSucceeded(result)
                    onSuccess()
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    super.onAuthenticationError(errorCode, errString)
                    val msg = when (errorCode) {
                        BiometricPrompt.ERROR_LOCKOUT,
                        BiometricPrompt.ERROR_LOCKOUT_PERMANENT ->
                            "Too many attempts. Biometric sensor locked — use device PIN/password or wait."
                        BiometricPrompt.ERROR_USER_CANCELED,
                        BiometricPrompt.ERROR_NEGATIVE_BUTTON,
                        BiometricPrompt.ERROR_CANCELED ->
                            "Authentication cancelled. App remains locked."
                        BiometricPrompt.ERROR_NO_BIOMETRICS -> {
                            onNotEnrolled?.invoke()
                            "No fingerprint enrolled in Android Settings."
                        }
                        else -> errString.toString()
                    }
                    onFailure(msg)
                }

                override fun onAuthenticationFailed() {
                    super.onAuthenticationFailed()
                }
            }
        )

        val builder = BiometricPrompt.PromptInfo.Builder()
            .setTitle(title)
            .setSubtitle(subtitle)

        if (allowDeviceCredential) {
            builder.setAllowedAuthenticators(
                BiometricManager.Authenticators.BIOMETRIC_STRONG or
                    BiometricManager.Authenticators.BIOMETRIC_WEAK or
                    BiometricManager.Authenticators.DEVICE_CREDENTIAL
            )
        } else {
            builder.setAllowedAuthenticators(
                BiometricManager.Authenticators.BIOMETRIC_STRONG or
                    BiometricManager.Authenticators.BIOMETRIC_WEAK
            )
            builder.setNegativeButtonText("Cancel")
        }

        prompt.authenticate(builder.build())
    }
}
