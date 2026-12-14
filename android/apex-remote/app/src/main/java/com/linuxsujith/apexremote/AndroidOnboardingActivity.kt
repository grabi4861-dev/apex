package com.linuxsujith.apexremote

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.View
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityAndroidOnboardingBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.security.BiometricCapabilityStatus
import com.linuxsujith.apexremote.storage.SecureConfigStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

class AndroidOnboardingActivity : AppCompatActivity() {

    private lateinit var binding: ActivityAndroidOnboardingBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private val requestCamPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            launchQrScanner()
        } else {
            Toast.makeText(
                this,
                "Camera permission denied. Use 'Enter Pairing Code or JSON' below.",
                Toast.LENGTH_LONG
            ).show()
        }
    }

    private val qrLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        val raw = res.data?.getStringExtra(QrScannerActivity.EXTRA_QR_JSON) ?: return@registerForActivityResult
        handlePairingInput(raw)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityAndroidOnboardingBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)
        updateStepDots(1)

        binding.btnOnboardThemeToggle.setOnClickListener {
            val isDark = (resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
                android.content.res.Configuration.UI_MODE_NIGHT_YES
            val next = if (isDark) "light" else "dark"
            store.setThemeMode(next)
            ApexRemoteApp.applyThemeMode(next)
        }
        binding.btnOnboardSkipTop.setOnClickListener {
            when {
                binding.stepNameContainer.visibility == View.VISIBLE -> {
                    binding.stepNameContainer.visibility = View.GONE
                    binding.stepPairContainer.visibility = View.VISIBLE
                    updateStepDots(2)
                }
                binding.stepPairContainer.visibility == View.VISIBLE -> showBiometricSetupStep()
                else -> completeOnboardingAndOpenApp()
            }
        }

        binding.btnOnboardContinue.setOnClickListener {
            val name = binding.etOnboardName.text.toString().trim()
            if (name.isBlank()) {
                Toast.makeText(this, "Please enter your display name.", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            store.saveUserDisplayName(name)
            binding.stepNameContainer.visibility = View.GONE
            binding.stepPairContainer.visibility = View.VISIBLE
            binding.tvOnboardGreeting.text = "Welcome, ${name}. Connect your laptop."
            updateStepDots(2)
        }

        binding.btnOnboardScanQr.setOnClickListener {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                launchQrScanner()
            } else {
                requestCamPerm.launch(Manifest.permission.CAMERA)
            }
        }

        binding.btnOnboardManualCode.setOnClickListener { promptManualPairDialog() }

        binding.btnOnboardSkip.setOnClickListener { showBiometricSetupStep() }

        binding.btnEnableBiometrics.setOnClickListener { triggerFirstTimeBiometricSetup() }
        binding.btnEnrollFingerprintSystem.setOnClickListener {
            runCatching { startActivity(BiometricAuthHelper.buildEnrollIntent()) }
        }
        binding.btnFinishOnboarding.setOnClickListener { completeOnboardingAndOpenApp() }
    }

    override fun onResume() {
        super.onResume()
        if (binding.stepBiometricContainer.visibility == View.VISIBLE) {
            refreshBiometricSetupStatus()
        }
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun launchQrScanner() {
        qrLauncher.launch(Intent(this, QrScannerActivity::class.java))
    }

    private fun promptManualPairDialog() {
        val pad = (18 * resources.displayMetrics.density).toInt()
        val container = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            setPadding(pad, pad / 2, pad, 0)
        }
        val codeInput = EditText(this).apply {
            hint = "Pairing code (e.g. APX-482910) or QR JSON"
            setTextColor(ContextCompat.getColor(this@AndroidOnboardingActivity, R.color.apex_on_surface))
        }
        val ipInput = EditText(this).apply {
            hint = "Laptop LAN IP (optional, leave blank to auto-discover)"
            setTextColor(ContextCompat.getColor(this@AndroidOnboardingActivity, R.color.apex_on_surface))
        }
        val portInput = EditText(this).apply {
            hint = "HTTPS Port (default 8765)"
            setText("8765")
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
            setTextColor(ContextCompat.getColor(this@AndroidOnboardingActivity, R.color.apex_on_surface))
        }
        val relayInput = EditText(this).apply {
            hint = "WSS Relay URL (optional, wss://... for off-LAN)"
            setTextColor(ContextCompat.getColor(this@AndroidOnboardingActivity, R.color.apex_on_surface))
        }
        container.addView(codeInput)
        container.addView(ipInput)
        container.addView(portInput)
        container.addView(relayInput)

        AlertDialog.Builder(this)
            .setTitle("Pair with Code or Manual IP")
            .setMessage("Enter the 6-digit pairing code shown on your laptop (leave IP blank on same Wi-Fi, or enter Laptop IP or WSS Relay URL).")
            .setView(container)
            .setPositiveButton("Pair") { _, _ ->
                val raw = codeInput.text.toString().trim()
                val host = ipInput.text.toString().trim()
                val port = portInput.text.toString().trim().toIntOrNull() ?: 8765
                val relay = relayInput.text.toString().trim()
                if (raw.isNotBlank()) handlePairingInput(raw, manualHost = host, manualPort = port, manualRelayUrl = relay)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun handlePairingInput(
        raw: String,
        manualHost: String = "",
        manualPort: Int = 8765,
        manualRelayUrl: String = ""
    ) {
        val obj = runCatching { JSONObject(raw) }.getOrNull()
        val laptopName = obj?.optString("laptop_name", "APEX Laptop") ?: "APEX Laptop"
        val host = obj?.optString("host", "") ?: manualHost
        binding.tvOnboardPairDetail.text = if (obj != null) {
            "Detected $laptopName ($host)\nConnecting & requesting laptop approval..."
        } else if (manualHost.isNotBlank()) {
            "Connecting to $manualHost:$manualPort with code $raw..."
        } else {
            "Searching Wi-Fi for laptop with code $raw..."
        }
        binding.btnOnboardScanQr.isEnabled = false
        binding.btnOnboardManualCode.isEnabled = false

        uiScope.launch {
            val res = withContext(Dispatchers.IO) {
                val onProgress: (String) -> Unit = { msg ->
                    runOnUiThread { binding.tvOnboardPairDetail.text = msg }
                }
                if (raw.trim().startsWith("{")) {
                    client.pairWithQrJson(raw, onProgress = onProgress)
                } else {
                    client.pairWithShortCode(
                        raw,
                        manualHost = manualHost,
                        manualPort = manualPort,
                        manualRelayUrl = manualRelayUrl,
                        onProgress = onProgress
                    )
                }
            }
            binding.btnOnboardScanQr.isEnabled = true
            binding.btnOnboardManualCode.isEnabled = true
            res.onSuccess { cfg ->
                client.startConnecting()
                binding.tvOnboardPairDetail.text = "Connected to ${cfg.laptopName}!"
                Toast.makeText(this@AndroidOnboardingActivity, "Paired with ${cfg.laptopName}", Toast.LENGTH_SHORT).show()
                showBiometricSetupStep()
            }.onFailure { err ->
                binding.tvOnboardPairDetail.text = client.lastDiagnostic?.formatSummary() ?: "Pairing failed: ${err.message}"
            }
        }
    }

    private fun updateStepDots(step: Int) {
        val density = resources.displayMetrics.density
        val activeW = (28 * density).toInt()
        val idleW = (10 * density).toInt()
        listOf(binding.dotStep1 to 1, binding.dotStep2 to 2, binding.dotStep3 to 3).forEach { (dot, idx) ->
            val lp = dot.layoutParams
            lp.width = if (idx == step) activeW else idleW
            dot.layoutParams = lp
            dot.setBackgroundResource(if (idx <= step) R.drawable.bg_btn_primary else R.drawable.bg_status_pill)
        }
    }

    private fun showBiometricSetupStep() {
        binding.stepNameContainer.visibility = View.GONE
        binding.stepPairContainer.visibility = View.GONE
        binding.stepBiometricContainer.visibility = View.VISIBLE
        updateStepDots(3)
        refreshBiometricSetupStatus()
    }

    private fun refreshBiometricSetupStatus() {
        val bioOnly = BiometricAuthHelper.getBiometricStatus(this, allowDeviceCredential = false)
        when (bioOnly) {
            BiometricCapabilityStatus.READY -> {
                binding.tvBiometricSetupTitle.text = "Fingerprint Enrolled & Ready"
                binding.tvBiometricSetupDesc.text =
                    "Tap below to verify your fingerprint via Android BiometricPrompt and protect APEX Remote."
                binding.btnEnableBiometrics.visibility = View.VISIBLE
                binding.btnEnrollFingerprintSystem.visibility = View.GONE
            }
            BiometricCapabilityStatus.NONE_ENROLLED -> {
                binding.tvBiometricSetupTitle.text = "No Fingerprint Enrolled Yet"
                binding.tvBiometricSetupDesc.text =
                    "Register a fingerprint in Android System Settings, then return to enable fingerprint protection (or use device PIN fallback)."
                binding.btnEnrollFingerprintSystem.visibility = View.VISIBLE
                binding.btnEnableBiometrics.text = "Use Device Lock / Retry Biometric"
            }
            else -> {
                binding.tvBiometricSetupTitle.text = "Biometric Sensor Unavailable"
                binding.tvBiometricSetupDesc.text =
                    "This device does not expose a biometric sensor. Device PIN/Pattern/Password lock will protect APEX Remote."
                binding.btnEnrollFingerprintSystem.visibility = View.VISIBLE
                binding.btnEnableBiometrics.text = "Verify with Device Lock"
            }
        }
    }

    private fun triggerFirstTimeBiometricSetup() {
        val allowPin = store.isDeviceCredentialFallbackAllowed()
        BiometricAuthHelper.authenticate(
            activity = this,
            title = "Enable APEX Biometric Lock",
            subtitle = "Verify your fingerprint to secure remote laptop control",
            allowDeviceCredential = allowPin,
            onSuccess = {
                store.setBiometricRequired(true)
                store.setBiometricSetupDone(true)
                ApexRemoteApp.app(this).isSessionUnlocked = true
                Toast.makeText(this, "Biometric security enabled.", Toast.LENGTH_SHORT).show()
                completeOnboardingAndOpenApp()
            },
            onFailure = { err ->
                binding.tvBiometricSetupDesc.text = err
            },
            onNotEnrolled = {
                binding.tvBiometricSetupTitle.text = "Fingerprint Not Registered"
                binding.tvBiometricSetupDesc.text =
                    "Open Android System Settings to enroll your fingerprint first."
                binding.btnEnrollFingerprintSystem.visibility = View.VISIBLE
            }
        )
    }

    private fun completeOnboardingAndOpenApp() {
        store.setOnboardingCompleted(true)
        if (!store.isBiometricSetupDone()) {
            store.setBiometricRequired(
                BiometricAuthHelper.canAuthenticate(this, allowDeviceCredential = true)
            )
            ApexRemoteApp.app(this).isSessionUnlocked = true
        }
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }
}
