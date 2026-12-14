package com.linuxsujith.apexremote

import android.app.Activity
import android.app.Application
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.appcompat.app.AppCompatDelegate
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.notifications.HealthSyncWorker
import com.linuxsujith.apexremote.notifications.NotificationHelper
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.security.BiometricCapabilityStatus
import com.linuxsujith.apexremote.storage.SecureConfigStore

class ApexRemoteApp : Application() {
    val remoteClient: ApexRemoteClient by lazy { ApexRemoteClient(this) }

    @Volatile
    var isSessionUnlocked: Boolean = false

    private var startedActivityCount = 0
    private var isConfigChanging = false

    override fun onCreate() {
        super.onCreate()
        val store = SecureConfigStore(this)
        applyThemeMode(store.getThemeMode())
        NotificationHelper.ensureChannels(this)
        HealthSyncWorker.schedule(this)

        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityCreated(activity: Activity, savedInstanceState: Bundle?) = Unit
            override fun onActivityStarted(activity: Activity) {
                startedActivityCount += 1
                isConfigChanging = false
                if (activity is SplashActivity ||
                    activity is AndroidOnboardingActivity ||
                    activity is BiometricLockActivity
                ) {
                    return
                }
                val cfgStore = SecureConfigStore(activity)
                if (cfgStore.isOnboardingCompleted() &&
                    cfgStore.isBiometricRequired() &&
                    !isSessionUnlocked &&
                    BiometricAuthHelper.getBiometricStatus(
                        activity,
                        allowDeviceCredential = cfgStore.isDeviceCredentialFallbackAllowed()
                    ) == BiometricCapabilityStatus.READY
                ) {
                    activity.startActivity(
                        Intent(activity, BiometricLockActivity::class.java)
                            .putExtra(BiometricLockActivity.EXTRA_RETURN_TO_CALLER, true)
                    )
                }
            }

            override fun onActivityResumed(activity: Activity) = Unit
            override fun onActivityPaused(activity: Activity) = Unit
            override fun onActivityStopped(activity: Activity) {
                isConfigChanging = activity.isChangingConfigurations
                startedActivityCount = (startedActivityCount - 1).coerceAtLeast(0)
                if (startedActivityCount == 0 && !isConfigChanging) {
                    // App moved to background: require biometric unlock on next foreground return
                    isSessionUnlocked = false
                }
            }

            override fun onActivitySaveInstanceState(activity: Activity, outState: Bundle) = Unit
            override fun onActivityDestroyed(activity: Activity) = Unit
        })
    }

    companion object {
        fun client(context: Context): ApexRemoteClient =
            (context.applicationContext as ApexRemoteApp).remoteClient

        fun app(context: Context): ApexRemoteApp =
            context.applicationContext as ApexRemoteApp

        fun applyThemeMode(mode: String) {
            val nightMode = when (mode.lowercase()) {
                "light" -> AppCompatDelegate.MODE_NIGHT_NO
                "system" -> AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM
                else -> AppCompatDelegate.MODE_NIGHT_YES
            }
            AppCompatDelegate.setDefaultNightMode(nightMode)
        }
    }
}
