package com.linuxsujith.apexremote.ui

import android.content.Context
import android.content.res.Configuration
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Interactive 3D Geometric Intelligence Object (Icosahedron wireframe + core sphere + orbital ring)
 * matching the Stitch APEX Control Center design.
 */
class ApexOrbView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    private data class Particle(
        var angle: Double,
        val radiusFactor: Float,
        val speed: Double,
        val yOffsetFactor: Float,
        val sizeDp: Float
    )

    private val phi = (1.0 + sqrt(5.0)) / 2.0
    private val vertices: Array<FloatArray>
    private val edges: List<Pair<Int, Int>>
    private val particles: List<Particle>

    private var rotX = 0.35
    private var rotY = 0.2
    private var tick = 0.0
    private var dragging = false
    private var lastTouchX = 0f
    private var lastTouchY = 0f

    var isConnecting: Boolean = false
    var isConnected: Boolean = false

    private val auraPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 3f
    }
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val edgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val nodePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }
    private val particlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }

    init {
        val raw = arrayOf(
            floatArrayOf(-1f, phi.toFloat(), 0f),
            floatArrayOf(1f, phi.toFloat(), 0f),
            floatArrayOf(-1f, -phi.toFloat(), 0f),
            floatArrayOf(1f, -phi.toFloat(), 0f),
            floatArrayOf(0f, -1f, phi.toFloat()),
            floatArrayOf(0f, 1f, phi.toFloat()),
            floatArrayOf(0f, -1f, -phi.toFloat()),
            floatArrayOf(0f, 1f, -phi.toFloat()),
            floatArrayOf(phi.toFloat(), 0f, -1f),
            floatArrayOf(phi.toFloat(), 0f, 1f),
            floatArrayOf(-phi.toFloat(), 0f, -1f),
            floatArrayOf(-phi.toFloat(), 0f, 1f)
        )
        vertices = Array(raw.size) { i ->
            val v = raw[i]
            val len = hypot(v[0].toDouble(), hypot(v[1].toDouble(), v[2].toDouble())).toFloat()
            floatArrayOf(v[0] / len, v[1] / len, v[2] / len)
        }

        val edgeList = mutableListOf<Pair<Int, Int>>()
        for (i in vertices.indices) {
            for (j in i + 1 until vertices.size) {
                val dx = vertices[i][0] - vertices[j][0]
                val dy = vertices[i][1] - vertices[j][1]
                val dz = vertices[i][2] - vertices[j][2]
                val d = sqrt((dx * dx + dy * dy + dz * dz).toDouble())
                if (d < 1.1) edgeList.add(i to j)
            }
        }
        edges = edgeList

        particles = List(24) { i ->
            Particle(
                angle = (i / 24.0) * Math.PI * 2.0,
                radiusFactor = 0.56f + (i % 3) * 0.08f,
                speed = (if (i % 2 == 0) 1.0 else -1.0) * (0.004 + (i % 4) * 0.0015),
                yOffsetFactor = ((i % 5) - 2) * 0.06f,
                sizeDp = 1.8f + (i % 3)
            )
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                dragging = true
                lastTouchX = event.x
                lastTouchY = event.y
                parent?.requestDisallowInterceptTouchEvent(true)
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                if (dragging) {
                    val dx = event.x - lastTouchX
                    val dy = event.y - lastTouchY
                    rotY += dx * 0.008
                    rotX += dy * 0.008
                    lastTouchX = event.x
                    lastTouchY = event.y
                    invalidate()
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                dragging = false
                parent?.requestDisallowInterceptTouchEvent(false)
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val cx = w / 2f
        val cy = h / 2f
        val dim = min(w, h)
        val isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        val breathe = (1.0 + sin(tick * 0.025) * 0.035).toFloat()

        // Soft ambient radial glow
        val auraRadius = dim * 0.44f
        auraPaint.shader = RadialGradient(
            cx,
            cy,
            auraRadius,
            intArrayOf(
                Color.argb(if (isDark) 46 else 36, 32, 181, 165),
                Color.argb(if (isDark) 12 else 30, 221, 226, 227),
                Color.TRANSPARENT
            ),
            floatArrayOf(0f, 0.6f, 1f),
            Shader.TileMode.CLAMP
        )
        canvas.drawCircle(cx, cy, auraRadius, auraPaint)

        // Subtle tilted orbital ring
        canvas.save()
        canvas.translate(cx, cy)
        canvas.rotate(Math.toDegrees(rotY * 0.35).toFloat())
        canvas.scale(1f, 0.38f)
        ringPaint.color = if (isDark) Color.argb(46, 221, 226, 227) else Color.argb(32, 23, 26, 29)
        ringPaint.strokeWidth = 1.4f * resources.displayMetrics.density
        canvas.drawCircle(0f, 0f, dim * 0.39f * breathe, ringPaint)
        canvas.restore()

        // Project 3D icosahedron vertices
        val cosX = cos(rotX)
        val sinX = sin(rotX)
        val cosY = cos(rotY)
        val sinY = sin(rotY)
        val fov = dim * 1.15f
        val dist = 4.2f
        val scale = 1.18f * breathe
        val projected = Array(vertices.size) { i ->
            val v = vertices[i]
            val x1 = v[0] * cosY - v[2] * sinY
            val z1 = v[2] * cosY + v[0] * sinY
            val y2 = v[1] * cosX - z1 * sinX
            val z2 = z1 * cosX + v[1] * sinX
            val factor = (fov / (dist + z2)).toFloat()
            floatArrayOf(cx + x1.toFloat() * scale * factor, cy + y2.toFloat() * scale * factor, z2.toFloat())
        }

        // Inner core sphere
        val coreR = dim * 0.135f * breathe
        corePaint.shader = RadialGradient(
            cx - coreR * 0.3f,
            cy - coreR * 0.3f,
            coreR * 1.25f,
            intArrayOf(
                Color.parseColor("#57DBC9"),
                Color.parseColor("#20B5A5"),
                Color.parseColor(if (isDark) "#003731" else "#006A60")
            ),
            floatArrayOf(0f, 0.55f, 1f),
            Shader.TileMode.CLAMP
        )
        canvas.drawCircle(cx, cy, coreR, corePaint)

        // Outer metallic wireframe edges
        val density = resources.displayMetrics.density
        for ((a, b) in edges) {
            val pa = projected[a]
            val pb = projected[b]
            val avgZ = (pa[2] + pb[2]) / 2f
            val alpha = max(0.18f, min(0.9f, 0.55f - avgZ * 0.35f))
            val aInt = (alpha * (if (isDark) 255 else 200)).toInt().coerceIn(25, 235)
            edgePaint.color = if (isDark) {
                Color.argb(aInt, 221, 226, 227)
            } else {
                Color.argb(aInt, 23, 26, 29)
            }
            edgePaint.strokeWidth = (if (avgZ < 0f) 2.1f else 1.1f) * density
            canvas.drawLine(pa[0], pa[1], pb[0], pb[1], edgePaint)
        }

        // Vertex nodes
        for (p in projected) {
            nodePaint.color = when {
                p[2] < 0f -> Color.parseColor("#20B5A5")
                isDark -> Color.parseColor("#92999F")
                else -> Color.parseColor("#5C5F62")
            }
            canvas.drawCircle(p[0], p[1], (if (p[2] < 0f) 3.2f else 2.0f) * density, nodePaint)
        }

        // Floating orbital particles
        particlePaint.color = if (isDark) Color.argb(115, 32, 181, 165) else Color.argb(90, 0, 106, 96)
        for (p in particles) {
            p.angle += p.speed
            val r = dim * 0.44f * (p.radiusFactor / 0.56f)
            val px = cx + cos(p.angle).toFloat() * r
            val py = cy + sin(p.angle).toFloat() * (r * 0.36f) + (dim * p.yOffsetFactor)
            canvas.drawCircle(px, py, p.sizeDp * density * 0.65f, particlePaint)
        }

        if (!dragging) {
            rotY += if (isConnecting) 0.018 else 0.0055
            rotX += 0.002
            tick += 1.0
        }
        postInvalidateOnAnimation()
    }
}
