package com.linuxsujith.apexremote

import android.Manifest
import android.animation.ObjectAnimator
import android.animation.ValueAnimator
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.view.MotionEvent
import android.view.View
import android.widget.EditText
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.annotation.OptIn
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.ExperimentalGetImage
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import android.util.Size
import java.util.concurrent.TimeUnit
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import com.linuxsujith.apexremote.databinding.ActivityQrScannerBinding
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class QrScannerActivity : AppCompatActivity() {

    private lateinit var binding: ActivityQrScannerBinding
    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private val handled = AtomicBoolean(false)
    private var boundCamera: Camera? = null
    private var torchOn = false
    private var beamAnimator: ObjectAnimator? = null

    private val requestCamera = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            binding.scannerFallbackBox.visibility = View.GONE
            startCamera()
        } else {
            showPermissionFallback(
                title = "Camera Permission Denied",
                message = "Camera access is required to scan the laptop QR code. Grant permission in App Settings or enter the pairing code / JSON manually."
            )
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityQrScannerBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.btnCloseScanner.setOnClickListener { finish() }
        binding.btnManualPair.setOnClickListener { promptManualInput() }
        binding.btnOpenAppSettings.setOnClickListener {
            startActivity(
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                    data = Uri.fromParts("package", packageName, null)
                }
            )
        }
        binding.btnToggleTorch.setOnClickListener {
            val cam = boundCamera ?: return@setOnClickListener
            if (cam.cameraInfo.hasFlashUnit()) {
                torchOn = !torchOn
                cam.cameraControl.enableTorch(torchOn)
                binding.btnToggleTorch.text = if (torchOn) "Flash On" else "Flash Off"
            } else {
                Toast.makeText(this, "No camera flash available.", Toast.LENGTH_SHORT).show()
            }
        }

        checkAndStartCamera()
        startScanBeamAnimation()
    }

    private fun startScanBeamAnimation() {
        beamAnimator?.cancel()
        val travel = 230f * resources.displayMetrics.density
        beamAnimator = ObjectAnimator.ofFloat(binding.qrScanBeam, "translationY", 0f, travel).apply {
            duration = 1900L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            start()
        }
    }

    override fun onResume() {
        super.onResume()
        handled.set(false)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED &&
            boundCamera == null
        ) {
            binding.scannerFallbackBox.visibility = View.GONE
            startCamera()
        }
    }

    private fun checkAndStartCamera() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera()
        } else {
            requestCamera.launch(Manifest.permission.CAMERA)
        }
    }

    private fun showPermissionFallback(title: String, message: String) {
        binding.tvScannerFallbackTitle.text = title
        binding.tvScannerFallbackMsg.text = message
        binding.scannerFallbackBox.visibility = View.VISIBLE
        binding.tvScannerStatus.text = title
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            runCatching {
                val provider = future.get()
                val preview = Preview.Builder().build().also {
                    it.surfaceProvider = binding.previewView.surfaceProvider
                }
                val options = BarcodeScannerOptions.Builder()
                    .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                    .build()
                val scanner = BarcodeScanning.getClient(options)

                val resSelector = ResolutionSelector.Builder()
                    .setResolutionStrategy(
                        ResolutionStrategy(Size(1280, 720), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER)
                    )
                    .build()

                val analysis = ImageAnalysis.Builder()
                    .setResolutionSelector(resSelector)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                    .also { imgAnalysis ->
                        imgAnalysis.setAnalyzer(cameraExecutor) { proxy ->
                            analyzeFrame(proxy, scanner)
                        }
                    }

                val selector = when {
                    provider.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA) -> CameraSelector.DEFAULT_BACK_CAMERA
                    provider.hasCamera(CameraSelector.DEFAULT_FRONT_CAMERA) -> CameraSelector.DEFAULT_FRONT_CAMERA
                    else -> error("No camera hardware detected on this Android device.")
                }

                provider.unbindAll()
                val cam = provider.bindToLifecycle(this, selector, preview, analysis)
                boundCamera = cam

                // Trigger center auto-focus and tap-to-focus for crisp laptop screen QR scanning
                val centerPoint = binding.previewView.meteringPointFactory.createPoint(0.5f, 0.5f)
                val autoFocus = FocusMeteringAction.Builder(centerPoint, FocusMeteringAction.FLAG_AF)
                    .setAutoCancelDuration(3, TimeUnit.SECONDS)
                    .build()
                runCatching { cam.cameraControl.startFocusAndMetering(autoFocus) }

                binding.previewView.setOnTouchListener { _, event ->
                    if (event.action == MotionEvent.ACTION_UP) {
                        val pt = binding.previewView.meteringPointFactory.createPoint(event.x, event.y)
                        val action = FocusMeteringAction.Builder(pt, FocusMeteringAction.FLAG_AF).build()
                        runCatching { cam.cameraControl.startFocusAndMetering(action) }
                    }
                    true
                }

                binding.tvScannerStatus.text = "Camera active — point at the APEX laptop QR code."
            }.onFailure { err ->
                showPermissionFallback(
                    title = "Camera Unavailable",
                    message = "Could not initialize camera (${err.message ?: "unknown error"}). Use manual pairing code or JSON."
                )
            }
        }, ContextCompat.getMainExecutor(this))
    }

    @OptIn(ExperimentalGetImage::class)
    private fun analyzeFrame(proxy: ImageProxy, scanner: com.google.mlkit.vision.barcode.BarcodeScanner) {
        val mediaImg = proxy.image
        if (mediaImg == null || handled.get()) {
            proxy.close()
            return
        }
        val input = InputImage.fromMediaImage(mediaImg, proxy.imageInfo.rotationDegrees)
        scanner.process(input)
            .addOnSuccessListener { codes ->
                for (code in codes) {
                    val raw = code.rawValue?.trim() ?: continue
                    val looksLikeApexQr = (raw.contains("APEX_REMOTE") &&
                        (raw.contains("pair_token") || raw.contains("short_code"))) ||
                        raw.startsWith("apex://pair")
                    if (looksLikeApexQr && handled.compareAndSet(false, true)) {
                        runOnUiThread { returnPairingPayload(raw) }
                        break
                    } else if (raw.isNotBlank()) {
                        runOnUiThread {
                            binding.tvScannerStatus.text = "Scanned QR is not an APEX pairing payload."
                        }
                    }
                }
            }
            .addOnFailureListener { err ->
                runOnUiThread {
                    binding.tvScannerStatus.text = "Align QR code inside frame (${err.localizedMessage ?: "scanning"})"
                }
            }
            .addOnCompleteListener { proxy.close() }
    }

    private fun promptManualInput() {
        val input = EditText(this).apply {
            hint = "APX-482910 or {\"v\":2,\"app\":\"APEX_REMOTE\",...}"
        }
        AlertDialog.Builder(this)
            .setTitle("Manual Pairing")
            .setMessage("Enter the 6-digit APX code or paste the pairing JSON from your laptop:")
            .setView(input)
            .setPositiveButton("Pair") { _, _ ->
                val raw = input.text?.toString()?.trim().orEmpty()
                if (raw.isNotBlank() && handled.compareAndSet(false, true)) {
                    returnPairingPayload(raw)
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun returnPairingPayload(payload: String) {
        setResult(RESULT_OK, Intent().putExtra(EXTRA_QR_JSON, payload))
        finish()
    }

    override fun onDestroy() {
        beamAnimator?.cancel()
        cameraExecutor.shutdown()
        super.onDestroy()
    }

    companion object {
        const val EXTRA_QR_JSON = "qr_json"
    }
}
