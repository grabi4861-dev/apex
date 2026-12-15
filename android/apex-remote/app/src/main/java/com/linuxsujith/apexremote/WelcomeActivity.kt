package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.animation.AlphaAnimation
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityWelcomeBinding
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.storage.SecureConfigStore
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.util.Locale

class WelcomeActivity : AppCompatActivity() {

    private lateinit var binding: ActivityWelcomeBinding
    private val navHandler = Handler(Looper.getMainLooper())
    private var navigated = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityWelcomeBinding.inflate(layoutInflater)
        setContentView(binding.root)

        val now = LocalTime.now()
        val store = SecureConfigStore(this)
        val userName = store.getUserDisplayName().trim()
        val baseGreeting = computeTimeGreeting(now)
        binding.tvGreeting.text = if (userName.isNotEmpty()) "${baseGreeting.removeSuffix(".")}, $userName." else baseGreeting
        val timeFmt = DateTimeFormatter.ofPattern("HH:mm", Locale.getDefault())
        binding.tvLocalTime.text = "LOCAL TIME · ${now.format(timeFmt)}"

        val cfg = store.loadConfig()
        val client = ApexRemoteApp.client(this)

        if (cfg != null) {
            binding.tvWelcomeDeviceName.text = cfg.laptopName
            val distro = store.getDistro()
            binding.tvWelcomeDeviceDetail.text = if (distro.isNotBlank()) {
                "$distro · ${cfg.host}:${cfg.httpsPort}"
            } else {
                "LAN ${cfg.host}:${cfg.httpsPort} · TLS Pinned"
            }
            binding.tvWelcomeSubtitle.text = if (userName.isNotEmpty()) {
                "Welcome back, $userName. Your laptop command bridge is ready for voice input."
            } else {
                "Your laptop command bridge is ready for voice input."
            }
        } else {
            binding.tvWelcomeDeviceName.text = "No Laptop Paired"
            binding.tvWelcomeDeviceDetail.text = "Tap Manage to pair with QR code or pairing code"
            binding.tvWelcomeSubtitle.text = if (userName.isNotEmpty()) {
                "Welcome, $userName. Pair your APEX laptop to enable remote voice control."
            } else {
                "Pair your APEX laptop to enable remote voice control."
            }
        }

        updateConnBadge(client.connectionState, cfg?.laptopName ?: "")

        val fade = AlphaAnimation(0f, 1f).apply { duration = 450 }
        binding.tvGreeting.startAnimation(fade)

        binding.btnWelcomeManage.setOnClickListener {
            navHandler.removeCallbacksAndMessages(null)
            startActivity(Intent(this, LaptopPairingActivity::class.java))
        }
        binding.btnOpenVoiceCommand.setOnClickListener { openMain() }
        navHandler.postDelayed({ openMain() }, 3000L)
    }

    private fun updateConnBadge(state: ConnectionState, laptopName: String) {
        when (state) {
            ConnectionState.CONNECTED -> {
                binding.welcomeConnDot.setBackgroundResource(R.drawable.bg_pill_green)
                binding.welcomeConnText.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
                binding.welcomeConnText.text = "Connected"
            }
            ConnectionState.SEARCHING,
            ConnectionState.QR_SCANNING,
            ConnectionState.PAIRING,
            ConnectionState.WAITING_FOR_APPROVAL,
            ConnectionState.CONNECTING,
            ConnectionState.RECONNECTING -> {
                binding.welcomeConnDot.setBackgroundResource(R.drawable.bg_pill_warning)
                binding.welcomeConnText.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
                binding.welcomeConnText.text = "Connecting..."
            }
            ConnectionState.DISCONNECTED,
            ConnectionState.CONNECTION_FAILED,
            ConnectionState.DEVICE_UNAVAILABLE -> {
                binding.welcomeConnDot.setBackgroundResource(R.drawable.bg_pill_red)
                binding.welcomeConnText.setTextColor(ContextCompat.getColor(this, R.color.apex_error))
                binding.welcomeConnText.text = when {
                    state == ConnectionState.DEVICE_UNAVAILABLE -> "Unavailable"
                    laptopName.isNotBlank() -> "Offline"
                    else -> "Disconnected"
                }
            }
            ConnectionState.NOT_PAIRED -> {
                binding.welcomeConnDot.setBackgroundResource(R.drawable.bg_pill_red)
                binding.welcomeConnText.setTextColor(ContextCompat.getColor(this, R.color.apex_on_surface_variant))
                binding.welcomeConnText.text = "Not Paired"
            }
        }
    }

    override fun onDestroy() {
        navHandler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    private fun openMain() {
        if (navigated || isFinishing) return
        navigated = true
        navHandler.removeCallbacksAndMessages(null)
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }

    companion object {
        fun computeTimeGreeting(time: LocalTime): String {
            val hour = time.hour
            return when {
                hour in 5..11 -> "Good morning."
                hour in 12..16 -> "Good afternoon."
                hour in 17..20 -> "Good evening."
                else -> "Good night."
            }
        }
    }
}
