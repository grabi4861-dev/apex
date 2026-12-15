package com.linuxsujith.apexremote.ui

import android.app.Activity
import android.content.Intent
import android.content.res.Configuration
import android.view.View
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.TextView
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.ApexRemoteApp
import com.linuxsujith.apexremote.LaptopPairingActivity
import com.linuxsujith.apexremote.MainActivity
import com.linuxsujith.apexremote.NotificationCentreActivity
import com.linuxsujith.apexremote.R
import com.linuxsujith.apexremote.SecurityBiometricActivity
import com.linuxsujith.apexremote.SettingsActivity
import com.linuxsujith.apexremote.VoiceRemoteActivity
import com.linuxsujith.apexremote.WebcamSnapshotActivity
import com.linuxsujith.apexremote.network.ConnectionState
import com.linuxsujith.apexremote.storage.SecureConfigStore

enum class NavTab {
    HOME,
    VOICE,
    DEVICES,
    CAMERA,
    ALERTS,
    SETTINGS,
    SYSTEM
}

object NavChrome {
    fun bindHeader(activity: Activity, subtitle: String? = null) {
        val subPill = activity.findViewById<TextView?>(R.id.headerSubtitlePill)
        if (subtitle != null && subPill != null) {
            subPill.text = subtitle
        }
        activity.findViewById<View?>(R.id.headerConnectionPill)?.setOnClickListener {
            if (activity !is LaptopPairingActivity) {
                activity.startActivity(Intent(activity, LaptopPairingActivity::class.java))
            }
        }
        activity.findViewById<ImageButton?>(R.id.headerThemeBtn)?.setOnClickListener {
            val store = SecureConfigStore(activity)
            val isDark = (activity.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
            val next = if (isDark) "light" else "dark"
            store.setThemeMode(next)
            ApexRemoteApp.applyThemeMode(next)
        }
        activity.findViewById<View?>(R.id.headerNotifWrap)?.setOnClickListener {
            if (activity !is NotificationCentreActivity) {
                activity.startActivity(Intent(activity, NotificationCentreActivity::class.java))
            }
        }
        activity.findViewById<ImageButton?>(R.id.headerSettingsBtn)?.setOnClickListener {
            if (activity !is SecurityBiometricActivity) {
                activity.startActivity(Intent(activity, SecurityBiometricActivity::class.java))
            }
        }
        refreshNotificationDot(activity)
    }

    fun refreshNotificationDot(activity: Activity) {
        val unread = SecureConfigStore(activity).getUnreadAlertCount()
        activity.findViewById<View?>(R.id.headerNotifDot)?.visibility =
            if (unread > 0) View.VISIBLE else View.GONE
    }

    fun updateHeaderConnection(activity: Activity, state: ConnectionState, detail: String) {
        val dot = activity.findViewById<View?>(R.id.headerConnectionDot) ?: return
        val txt = activity.findViewById<TextView?>(R.id.headerConnectionText) ?: return
        val cfg = SecureConfigStore(activity).loadConfig()
        val hostPrefix = cfg?.laptopName?.takeIf { it.isNotBlank() }

        when (state) {
            ConnectionState.CONNECTED -> {
                dot.setBackgroundResource(R.drawable.bg_pill_green)
                txt.setTextColor(ContextCompat.getColor(activity, R.color.apex_success))
                txt.text = if (hostPrefix != null) "$hostPrefix · Online" else detail.ifBlank { "Online" }
            }
            ConnectionState.SEARCHING,
            ConnectionState.QR_SCANNING,
            ConnectionState.PAIRING,
            ConnectionState.WAITING_FOR_APPROVAL,
            ConnectionState.CONNECTING,
            ConnectionState.RECONNECTING -> {
                dot.setBackgroundResource(R.drawable.bg_pill_warning)
                txt.setTextColor(ContextCompat.getColor(activity, R.color.apex_warning))
                val label = when (state) {
                    ConnectionState.SEARCHING -> "Searching"
                    ConnectionState.QR_SCANNING -> "QR Scanning"
                    ConnectionState.PAIRING -> "Pairing"
                    ConnectionState.WAITING_FOR_APPROVAL -> "Waiting Approval"
                    ConnectionState.RECONNECTING -> "Reconnecting"
                    else -> "Connecting"
                }
                txt.text = if (hostPrefix != null) "$hostPrefix · $label" else detail.ifBlank { "$label..." }
            }
            ConnectionState.DISCONNECTED,
            ConnectionState.CONNECTION_FAILED,
            ConnectionState.DEVICE_UNAVAILABLE -> {
                dot.setBackgroundResource(R.drawable.bg_pill_error)
                txt.setTextColor(ContextCompat.getColor(activity, R.color.apex_error))
                val suffix = when (state) {
                    ConnectionState.CONNECTION_FAILED -> "Connection Failed"
                    ConnectionState.DEVICE_UNAVAILABLE -> "Unavailable"
                    else -> "Offline"
                }
                txt.text = if (hostPrefix != null) "$hostPrefix · $suffix" else suffix
            }
            ConnectionState.NOT_PAIRED -> {
                dot.setBackgroundResource(R.drawable.bg_pill_error)
                txt.setTextColor(ContextCompat.getColor(activity, R.color.apex_on_surface_variant))
                txt.text = "Not Paired · Tap to connect"
            }
        }
        refreshNotificationDot(activity)
    }

    fun bindBottomNav(activity: Activity, activeTab: NavTab) {
        val navHome = activity.findViewById<View?>(R.id.navHome) ?: return
        val navVoice = activity.findViewById<View?>(R.id.navVoice)
        val navDevices = activity.findViewById<View?>(R.id.navDevices)
        val navCamera = activity.findViewById<View?>(R.id.navSystem)
        val navSettings = activity.findViewById<View?>(R.id.navSettings)

        val accent = ContextCompat.getColor(activity, R.color.apex_accent)
        val muted = ContextCompat.getColor(activity, R.color.apex_on_surface_variant)

        styleTab(activity, R.id.navHomePill, R.id.navHomeIcon, R.id.navHomeLabel, activeTab == NavTab.HOME, accent, muted)
        styleTab(activity, R.id.navVoicePill, R.id.navVoiceIcon, R.id.navVoiceLabel, activeTab == NavTab.VOICE, accent, muted)
        styleTab(activity, R.id.navDevicesPill, R.id.navDevicesIcon, R.id.navDevicesLabel, activeTab == NavTab.DEVICES, accent, muted)
        styleTab(activity, R.id.navSystemPill, R.id.navSystemIcon, R.id.navSystemLabel, activeTab == NavTab.CAMERA, accent, muted)
        styleTab(activity, R.id.navSettingsPill, R.id.navSettingsIcon, R.id.navSettingsLabel, activeTab == NavTab.SETTINGS, accent, muted)

        refreshNotificationDot(activity)

        navHome.setOnClickListener {
            if (activeTab != NavTab.HOME) {
                activity.startActivity(Intent(activity, MainActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                })
                if (activity !is MainActivity) activity.finish()
            }
        }
        navVoice?.setOnClickListener {
            if (activeTab != NavTab.VOICE) {
                activity.startActivity(Intent(activity, VoiceRemoteActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                })
                if (activity !is MainActivity) activity.finish()
            }
        }
        navDevices?.setOnClickListener {
            if (activeTab != NavTab.DEVICES) {
                activity.startActivity(Intent(activity, LaptopPairingActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                })
                if (activity !is MainActivity) activity.finish()
            }
        }
        navCamera?.setOnClickListener {
            if (activeTab != NavTab.CAMERA) {
                activity.startActivity(Intent(activity, WebcamSnapshotActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                })
                if (activity !is MainActivity) activity.finish()
            }
        }
        navSettings?.setOnClickListener {
            if (activeTab != NavTab.SETTINGS) {
                activity.startActivity(Intent(activity, SettingsActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                })
                if (activity !is MainActivity) activity.finish()
            }
        }
    }

    private fun styleTab(
        activity: Activity,
        pillId: Int,
        iconId: Int,
        labelId: Int,
        active: Boolean,
        accent: Int,
        muted: Int
    ) {
        val color = if (active) accent else muted
        activity.findViewById<View?>(pillId)?.setBackgroundResource(if (active) R.drawable.bg_nav_pill else 0)
        activity.findViewById<ImageView?>(iconId)?.setColorFilter(color)
        activity.findViewById<TextView?>(labelId)?.setTextColor(color)
    }
}
