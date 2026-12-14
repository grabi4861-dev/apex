package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.appcompat.app.AppCompatActivity
import com.linuxsujith.apexremote.databinding.ActivitySplashBinding
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.storage.SecureConfigStore

class SplashActivity : AppCompatActivity() {

    private lateinit var binding: ActivitySplashBinding
    private val handler = Handler(Looper.getMainLooper())
    private var movedNext = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivitySplashBinding.inflate(layoutInflater)
        setContentView(binding.root)

        val store = SecureConfigStore(this)
        val client = ApexRemoteApp.client(this)
        val paired = store.isPaired()
        if (paired) {
            client.startConnecting()
            binding.splashStatusText.text = "Establishing encrypted laptop link..."
        } else {
            binding.splashStatusText.text = "Initializing APEX Executive Remote..."
        }

        binding.btnEnterCommandCentre.setOnClickListener { routeNext() }
        handler.postDelayed({ routeNext() }, 1050L)
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    private fun routeNext() {
        if (movedNext || isFinishing) return
        movedNext = true
        val store = SecureConfigStore(this)
        val app = ApexRemoteApp.app(this)
        val needsLock = store.isOnboardingCompleted() &&
            store.isBiometricRequired() &&
            !app.isSessionUnlocked &&
            BiometricAuthHelper.canAuthenticate(this, allowDeviceCredential = store.isDeviceCredentialFallbackAllowed())

        val next = when {
            !store.isOnboardingCompleted() -> Intent(this, AndroidOnboardingActivity::class.java)
            needsLock -> Intent(this, BiometricLockActivity::class.java)
            else -> {
                app.isSessionUnlocked = true
                Intent(this, WelcomeActivity::class.java)
            }
        }
        startActivity(next)
        finish()
    }
}
