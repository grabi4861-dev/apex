package com.linuxsujith.apexremote

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityRemoteTerminalBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.security.BiometricAuthHelper
import com.linuxsujith.apexremote.storage.SecureConfigStore
import com.linuxsujith.apexremote.ui.NavChrome
import com.linuxsujith.apexremote.ui.NavTab
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class RemoteTerminalActivity : AppCompatActivity() {

    private lateinit var binding: ActivityRemoteTerminalBinding
    private lateinit var client: ApexRemoteClient
    private lateinit var store: SecureConfigStore
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private var biometricUnlocked = false
    private var activeExecId: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityRemoteTerminalBinding.inflate(layoutInflater)
        setContentView(binding.root)

        client = ApexRemoteApp.client(this)
        store = SecureConfigStore(this)

        NavChrome.bindHeader(this, "TERMINAL")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        val quickCmds = listOf("uname -a", "uptime", "free -h", "df -h", "ls -la", "ip a", "systemctl --user status apex-agent.service")
        val density = resources.displayMetrics.density
        quickCmds.forEach { cmd ->
            val tv = TextView(this).apply {
                text = cmd
                setBackgroundResource(R.drawable.bg_status_pill)
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
                textSize = 11f
                setPadding((12 * density).toInt(), (6 * density).toInt(), (12 * density).toInt(), (6 * density).toInt())
                val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                lp.marginEnd = (8 * density).toInt()
                layoutParams = lp
                setOnClickListener {
                    binding.etTerminalCmd.setText(cmd)
                    runCommand(cmd, confirmed = false)
                }
            }
            binding.llQuickCmdChips.addView(tv)
        }

        binding.btnRunTerm.setOnClickListener {
            val cmd = binding.etTerminalCmd.text.toString().trim()
            if (cmd.isNotBlank()) runCommand(cmd, confirmed = false)
        }
        binding.etTerminalCmd.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_SEND) {
                val cmd = binding.etTerminalCmd.text.toString().trim()
                if (cmd.isNotBlank()) runCommand(cmd, confirmed = false)
                true
            } else false
        }
        binding.btnCancelTerm.setOnClickListener {
            activeExecId?.let { eid ->
                uiScope.launch {
                    withContext(Dispatchers.IO) { client.cancelRemoteTerminal(eid) }
                }
            }
        }
        binding.btnCopyTerminal.setOnClickListener {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("APEX Terminal Output", binding.tvTerminalOutput.text))
            Toast.makeText(this, "Terminal output copied.", Toast.LENGTH_SHORT).show()
        }

        authenticateForTerminal()
    }

    override fun onStart() {
        super.onStart()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        NavChrome.bindBottomNav(this, NavTab.HOME)
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun authenticateForTerminal() {
        if (!store.isBiometricRequired()) {
            biometricUnlocked = true
            onUnlocked()
            return
        }
        BiometricAuthHelper.authenticate(
            this,
            title = "Unlock APEX Remote Terminal",
            subtitle = "Verify your identity to execute allowlisted laptop commands",
            allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
            onSuccess = {
                biometricUnlocked = true
                onUnlocked()
            },
            onFailure = { err ->
                Toast.makeText(this, "Biometric authentication required: $err", Toast.LENGTH_LONG).show()
                finish()
            }
        )
    }

    private fun onUnlocked() {
        binding.pillTermStatus.text = "AUTHORIZED"
        binding.pillTermStatus.setBackgroundResource(R.drawable.bg_pill_green)
        binding.pillTermStatus.setTextColor(ContextCompat.getColor(this, R.color.apex_success))
        loadHistory()
    }

    private fun loadHistory() {
        if (!store.isPaired()) return
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchTerminalHistory() }
            res.onSuccess { arr ->
                val recent = mutableListOf<String>()
                for (i in 0 until minOf(arr.length(), 4)) {
                    recent.add(arr.optJSONObject(i)?.optString("command", "") ?: "")
                }
                binding.tvTermHistoryLabel.text = "Recent: ${recent.filter { it.isNotBlank() }.joinToString(" · ").ifBlank { "(none)" }}"
            }
        }
    }

    private fun runCommand(cmd: String, confirmed: Boolean) {
        if (!biometricUnlocked) {
            authenticateForTerminal()
            return
        }
        if (!store.isPaired()) {
            Toast.makeText(this, "Pair a laptop first.", Toast.LENGTH_SHORT).show()
            return
        }
        val eid = "term_${java.util.UUID.randomUUID().toString().replace("-", "").take(10)}"
        activeExecId = eid
        binding.pillTermStatus.text = "RUNNING"
        binding.pillTermStatus.setBackgroundResource(R.drawable.bg_pill_warning)
        binding.pillTermStatus.setTextColor(ContextCompat.getColor(this, R.color.apex_warning))
        binding.btnCancelTerm.visibility = View.VISIBLE
        binding.btnRunTerm.isEnabled = false

        uiScope.launch {
            val res = withContext(Dispatchers.IO) {
                client.execRemoteTerminal(
                    command = cmd,
                    confirmed = confirmed,
                    biometricVerified = biometricUnlocked,
                    execId = eid
                )
            }
            binding.btnCancelTerm.visibility = View.GONE
            binding.btnRunTerm.isEnabled = true
            res.onSuccess { obj ->
                activeExecId = null
                if (obj.optBoolean("confirmation_required", false)) {
                    binding.pillTermStatus.text = "CONFIRM"
                    AlertDialog.Builder(this@RemoteTerminalActivity)
                        .setTitle("Confirm Sensitive Terminal Command")
                        .setMessage("Command: $cmd\n\n${obj.optString("reason")}")
                        .setPositiveButton("Execute") { _, _ -> runCommand(cmd, confirmed = true) }
                        .setNegativeButton("Cancel", null)
                        .show()
                    return@onSuccess
                }
                val ok = obj.optBoolean("ok", false)
                val rc = obj.optInt("returncode", -1)
                val out = obj.optString("stdout", "")
                val err = obj.optString("stderr", "")
                val topErr = obj.optString("error", "")
                binding.pillTermStatus.text = if (ok) "OK (rc=0)" else "ERROR"
                binding.pillTermStatus.setBackgroundResource(if (ok) R.drawable.bg_pill_green else R.drawable.bg_pill_error)
                binding.pillTermStatus.setTextColor(ContextCompat.getColor(this@RemoteTerminalActivity, if (ok) R.color.apex_success else R.color.apex_error))

                val display = buildString {
                    append("$ $cmd\n")
                    if (out.isNotBlank()) append(out.trimEnd()).append("\n")
                    if (err.isNotBlank()) append("[stderr]\n").append(err.trimEnd()).append("\n")
                    if (!ok && topErr.isNotBlank()) append("[blocked/error] ").append(topErr).append("\n")
                    append("[exit=$rc]\n")
                }
                binding.tvTerminalOutput.text = display
                loadHistory()
            }.onFailure { err ->
                binding.pillTermStatus.text = "FAILED"
                binding.pillTermStatus.setBackgroundResource(R.drawable.bg_pill_error)
                binding.tvTerminalOutput.text = "Connection error: ${err.message}"
            }
        }
    }
}
