package com.linuxsujith.apexremote

import android.os.Bundle
import android.view.LayoutInflater
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.ArrayAdapter
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityQuickMacrosBinding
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
import org.json.JSONArray
import org.json.JSONObject

class QuickMacrosActivity : AppCompatActivity() {

    private lateinit var binding: ActivityQuickMacrosBinding
    private lateinit var client: ApexRemoteClient
    private lateinit var store: SecureConfigStore
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityQuickMacrosBinding.inflate(layoutInflater)
        setContentView(binding.root)

        client = ApexRemoteApp.client(this)
        store = SecureConfigStore(this)

        NavChrome.bindHeader(this, "MACROS")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        binding.btnAddCustomMacro.setOnClickListener { showAddMacroDialog() }
    }

    override fun onStart() {
        super.onStart()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
        NavChrome.bindBottomNav(this, NavTab.HOME)
        loadMacros()
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun loadMacros() {
        if (!store.isPaired()) {
            binding.tvMacroStatus.text = "Pair your APEX laptop to load and execute macros."
            return
        }
        binding.tvMacroStatus.text = "Loading registered macros..."
        uiScope.launch {
            val res = withContext(Dispatchers.IO) { client.fetchMacros() }
            res.onSuccess { arr ->
                binding.tvMacroStatus.text = "${arr.length()} registered macros ready"
                renderMacros(arr)
            }.onFailure { err ->
                binding.tvMacroStatus.text = "Could not load macros: ${err.message}"
            }
        }
    }

    private fun renderMacros(arr: JSONArray) {
        binding.llMacroContainer.removeAllViews()
        val density = resources.displayMetrics.density
        for (i in 0 until arr.length()) {
            val m = arr.optJSONObject(i) ?: continue
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                setBackgroundResource(R.drawable.bg_card)
                val p = (14 * density).toInt()
                setPadding(p, p, p, p)
                val lp = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
                lp.bottomMargin = (10 * density).toInt()
                layoutParams = lp
                isClickable = true
                isFocusable = true
            }
            val info = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val titleTv = TextView(this).apply {
                text = m.optString("title")
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
                textSize = 14f
                setTypeface(typeface, android.graphics.Typeface.BOLD)
            }
            val subTv = TextView(this).apply {
                text = "${m.optString("action_kind")}: ${m.optString("action_target")} · Level ${m.optInt("permission_level", 1)}"
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
                textSize = 11f
            }
            info.addView(titleTv)
            info.addView(subTv)

            val runBadge = TextView(this).apply {
                val reqConf = m.optBoolean("requires_confirmation", false)
                text = if (reqConf) "CONFIRM" else "RUN"
                setBackgroundResource(if (reqConf) R.drawable.bg_pill_red else R.drawable.bg_pill_green)
                setTextColor(ContextCompat.getColor(context, if (reqConf) R.color.apex_accent_soft else R.color.apex_success))
                textSize = 11f
                setTypeface(typeface, android.graphics.Typeface.BOLD)
                setPadding((12 * density).toInt(), (6 * density).toInt(), (12 * density).toInt(), (6 * density).toInt())
            }

            card.addView(info)
            card.addView(runBadge)
            card.setOnClickListener { triggerMacro(m) }
            if (!m.optBoolean("is_builtin", true)) {
                card.setOnLongClickListener {
                    confirmDeleteMacro(m.optString("macro_id"), m.optString("title"))
                    true
                }
            }
            binding.llMacroContainer.addView(card)
        }
    }

    private fun triggerMacro(m: JSONObject) {
        val mid = m.optString("macro_id")
        val title = m.optString("title")
        val needsConfirm = m.optBoolean("requires_confirmation", false)
        val level = m.optInt("permission_level", 1)

        val runBlock: (Boolean) -> Unit = { confirmed ->
            binding.tvMacroStatus.text = "Executing '$title'..."
            uiScope.launch {
                val res = withContext(Dispatchers.IO) { client.executeMacro(mid, confirmed = confirmed) }
                res.onSuccess { obj ->
                    val ok = obj.optBoolean("ok", false)
                    val msg = obj.optString("message").ifBlank { obj.optString("error", "Done") }
                    binding.tvMacroStatus.text = if (ok) "OK: $msg" else "Denied/Failed: $msg"
                    Toast.makeText(this@QuickMacrosActivity, msg, Toast.LENGTH_SHORT).show()
                }.onFailure { err ->
                    binding.tvMacroStatus.text = "Error: ${err.message}"
                }
            }
        }

        if (!needsConfirm) {
            runBlock(false)
            return
        }

        val confirmAndRun = {
            AlertDialog.Builder(this)
                .setTitle("Confirm Macro")
                .setMessage("Execute '$title' on ${store.loadConfig()?.laptopName ?: "your laptop"}?")
                .setPositiveButton("Execute") { _, _ -> runBlock(true) }
                .setNegativeButton("Cancel", null)
                .show()
        }

        if (level >= 3 && store.isBiometricRequired()) {
            BiometricAuthHelper.authenticate(
                this,
                title = "Authorize Protected Macro",
                subtitle = "Confirm identity to run '$title'",
                allowDeviceCredential = store.isDeviceCredentialFallbackAllowed(),
                onSuccess = { confirmAndRun() },
                onFailure = { err -> Toast.makeText(this, err, Toast.LENGTH_SHORT).show() }
            )
        } else {
            confirmAndRun()
        }
    }

    private fun confirmDeleteMacro(macroId: String, title: String) {
        AlertDialog.Builder(this)
            .setTitle("Delete Custom Macro")
            .setMessage("Remove '$title'?")
            .setPositiveButton("Delete") { _, _ ->
                uiScope.launch {
                    withContext(Dispatchers.IO) { client.deleteMacro(macroId) }
                    loadMacros()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showAddMacroDialog() {
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val p = (18 * resources.displayMetrics.density).toInt()
            setPadding(p, p, p, p)
        }
        val etTitle = EditText(this).apply { hint = "Macro title (e.g., Open VS Code)" }
        val spKind = Spinner(this).apply {
            adapter = ArrayAdapter(
                this@QuickMacrosActivity,
                android.R.layout.simple_spinner_dropdown_item,
                listOf("app", "folder", "browser", "system", "news")
            )
        }
        val etTarget = EditText(this).apply { hint = "Target (e.g., VS Code, Documents, https://...)" }
        val cbConfirm = CheckBox(this).apply { text = "Require confirmation before running" }
        wrap.addView(etTitle)
        wrap.addView(spKind)
        wrap.addView(etTarget)
        wrap.addView(cbConfirm)

        AlertDialog.Builder(this)
            .setTitle("New Registered Macro")
            .setView(wrap)
            .setPositiveButton("Create") { _, _ ->
                uiScope.launch {
                    val res = withContext(Dispatchers.IO) {
                        client.createMacro(
                            title = etTitle.text.toString().trim(),
                            actionKind = spKind.selectedItem.toString(),
                            actionTarget = etTarget.text.toString().trim(),
                            requiresConfirmation = cbConfirm.isChecked
                        )
                    }
                    res.onSuccess { loadMacros() }
                        .onFailure { Toast.makeText(this@QuickMacrosActivity, "Failed: ${it.message}", Toast.LENGTH_SHORT).show() }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}
