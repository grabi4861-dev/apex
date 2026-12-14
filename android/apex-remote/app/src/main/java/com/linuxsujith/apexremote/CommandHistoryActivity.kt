package com.linuxsujith.apexremote

import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.linuxsujith.apexremote.databinding.ActivityCommandHistoryBinding
import com.linuxsujith.apexremote.network.ApexRemoteClient
import com.linuxsujith.apexremote.storage.SecureConfigStore
import com.linuxsujith.apexremote.ui.NavChrome
import com.linuxsujith.apexremote.ui.NavTab
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.Locale

class CommandHistoryActivity : AppCompatActivity() {

    private lateinit var binding: ActivityCommandHistoryBinding
    private lateinit var store: SecureConfigStore
    private lateinit var client: ApexRemoteClient
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityCommandHistoryBinding.inflate(layoutInflater)
        setContentView(binding.root)

        store = SecureConfigStore(this)
        client = ApexRemoteApp.client(this)

        binding.btnBackHistory.setOnClickListener { finish() }
        NavChrome.bindBottomNav(this, NavTab.HOME)
    }

    override fun onStart() {
        super.onStart()
        renderCommands()
        if (store.isPaired()) {
            uiScope.launch {
                withContext(Dispatchers.IO) { client.fetchCommands() }
                renderCommands()
            }
        }
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun renderCommands() {
        val list = store.getCommandHistory()
        binding.tvHistoryCountPill.text = "${list.size} entries"
        val container = binding.historyListContainer
        container.removeAllViews()

        if (list.isEmpty()) {
            val empty = TextView(this).apply {
                text = "No remote commands recorded yet. Commands issued via voice or text will appear here with execution results."
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
                textSize = 13f
                setPadding(dp(16), dp(20), dp(16), dp(20))
                setBackgroundResource(R.drawable.bg_card)
            }
            container.addView(empty)
            return
        }

        for (item in list) {
            container.addView(buildCommandCard(item))
        }
    }

    private fun buildCommandCard(item: JSONObject): View {
        val cmdText = item.optString("command_text", "")
        val status = item.optString("status", "completed").lowercase(Locale.US)
        val ok = status == "completed" || status == "success"
        val resultText = item.optString("result_text", "").ifBlank { item.optString("error_text", "") }
        val ts = item.optString("created_at", "")
        val durMs = item.optLong("duration_ms", 0L)

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_card)
            setPadding(dp(14), dp(14), dp(14), dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }

        val topRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }

        val cmdTv = TextView(this).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            text = "“$cmdText”"
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
            textSize = 15f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }

        val badgeTv = TextView(this).apply {
            text = if (ok) "SUCCESS" else status.uppercase(Locale.US)
            textSize = 10f
            setPadding(dp(8), dp(2), dp(8), dp(2))
            setBackgroundResource(if (ok) R.drawable.bg_pill_green else R.drawable.bg_pill_error)
            setTextColor(ContextCompat.getColor(context, if (ok) R.color.apex_success else R.color.apex_error))
        }

        topRow.addView(cmdTv)
        topRow.addView(badgeTv)
        card.addView(topRow)

        if (resultText.isNotBlank()) {
            val resTv = TextView(this).apply {
                text = resultText
                setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
                textSize = 13f
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { topMargin = dp(6) }
            }
            card.addView(resTv)
        }

        val footer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(10) }
        }

        val durStr = if (durMs > 0L) " · ${String.format(Locale.US, "%.1fs", durMs / 1000.0)}" else ""
        val metaTv = TextView(this).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            text = "$ts$durStr"
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface_variant))
            textSize = 11f
        }

        val repeatBtn = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundResource(R.drawable.bg_status_pill)
            setPadding(dp(10), dp(5), dp(10), dp(5))
            isClickable = true
            isFocusable = true
            setOnClickListener {
                startActivity(Intent(context, VoiceRemoteActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
                    putExtra(VoiceRemoteActivity.EXTRA_REPEAT_COMMAND, cmdText)
                })
                finish()
            }
        }
        repeatBtn.addView(ImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(13), dp(13))
            setImageResource(R.drawable.ic_replay)
            setColorFilter(ContextCompat.getColor(context, R.color.apex_accent_soft))
        })
        repeatBtn.addView(TextView(this).apply {
            text = "Repeat"
            setTextColor(ContextCompat.getColor(context, R.color.apex_on_surface))
            textSize = 11f
            setPadding(dp(4), 0, 0, 0)
        })

        footer.addView(metaTv)
        footer.addView(repeatBtn)
        card.addView(footer)
        return card
    }
}
