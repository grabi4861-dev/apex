package com.linuxsujith.apexremote.ui

import android.content.Context
import android.content.res.Configuration
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.Shader
import android.util.AttributeSet
import android.view.View
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

/**
 * 3D Harmonic Concentric Audio Visualizer matching the Stitch Voice Remote screen.
 */
class VoiceHarmonicView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    enum class VisualState {
        READY, LISTENING, PROCESSING, EXECUTING, SPEAKING, COMPLETED, FAILED
    }

    var visualState: VisualState = VisualState.READY
        set(value) {
            field = value
            invalidate()
        }

    var rmsLevel: Float = 0f

    private var phase = 0.0
    private val path = Path()
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
    }
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val cx = w / 2f
        val cy = h / 2f
        val dim = min(w, h)
        val density = resources.displayMetrics.density
        val isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES

        val baseAmp = when (visualState) {
            VisualState.LISTENING -> 20f + rmsLevel.coerceIn(0f, 1f) * 18f
            VisualState.SPEAKING -> 18f
            VisualState.PROCESSING, VisualState.EXECUTING -> 12f
            VisualState.COMPLETED -> 8f
            VisualState.FAILED -> 6f
            VisualState.READY -> 4f
        } * (dim / 420f)

        val speed = when (visualState) {
            VisualState.PROCESSING, VisualState.EXECUTING -> 0.08
            VisualState.LISTENING, VisualState.SPEAKING -> 0.05
            else -> 0.025
        }

        val primaryRingColor = if (visualState == VisualState.FAILED) {
            Color.argb(185, 186, 26, 26)
        } else {
            Color.argb(215, 32, 181, 165)
        }

        val points = 72
        for (layer in 0 until 4) {
            val baseR = dim * (0.20f + layer * 0.068f)
            path.reset()
            for (i in 0..points) {
                val a = (i.toDouble() / points) * Math.PI * 2.0
                val wave = sin(a * (4 + layer) + phase * (1.0 + layer * 0.25)) * (baseAmp * (1f - layer * 0.16f))
                val r = baseR + wave.toFloat()
                val x = cx + cos(a).toFloat() * r
                val y = cy + sin(a).toFloat() * r * (0.78f + layer * 0.05f)
                if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            path.close()

            ringPaint.color = if (layer == 0) {
                primaryRingColor
            } else {
                val alpha = ((if (isDark) 0.42f else 0.28f) - layer * 0.06f).coerceAtLeast(0.08f)
                val aInt = (alpha * 255).toInt()
                if (isDark) Color.argb(aInt, 221, 226, 227) else Color.argb(aInt, 23, 26, 29)
            }
            ringPaint.strokeWidth = (if (layer == 0) 2.5f else 1.25f) * density
            canvas.drawPath(path, ringPaint)
        }

        val coreRadius = dim * 0.105f + baseAmp * 0.15f
        corePaint.shader = RadialGradient(
            cx,
            cy,
            coreRadius * 1.25f,
            intArrayOf(
                Color.parseColor(if (visualState == VisualState.FAILED) "#FF897D" else "#57DBC9"),
                Color.parseColor(if (visualState == VisualState.FAILED) "#BA1A1A" else "#006A60")
            ),
            floatArrayOf(0f, 1f),
            Shader.TileMode.CLAMP
        )
        canvas.drawCircle(cx, cy, coreRadius, corePaint)

        phase += speed
        postInvalidateOnAnimation()
    }
}
