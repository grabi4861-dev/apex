package com.linuxsujith.apexremote

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.os.Bundle
import android.util.Base64
import android.view.View
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import com.linuxsujith.apexremote.databinding.ActivityDocumentScannerBinding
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
import java.io.ByteArrayOutputStream
import java.io.File

class DocumentScannerActivity : AppCompatActivity() {

    private lateinit var binding: ActivityDocumentScannerBinding
    private lateinit var client: ApexRemoteClient
    private lateinit var store: SecureConfigStore
    private val uiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private var imageCapture: ImageCapture? = null
    private var capturedBitmap: Bitmap? = null
    private var extractedOcrText: String = ""

    private val requestCamPerm = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) startCamera() else Toast.makeText(this, "Camera permission is required to scan documents.", Toast.LENGTH_LONG).show()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityDocumentScannerBinding.inflate(layoutInflater)
        setContentView(binding.root)

        client = ApexRemoteApp.client(this)
        store = SecureConfigStore(this)
        NavChrome.bindHeader(this, "SCANNER")
        NavChrome.bindBottomNav(this, NavTab.HOME)

        binding.btnCaptureScan.setOnClickListener { capturePhoto() }
        binding.btnRotateScan.setOnClickListener { rotateBitmap() }
        binding.btnEnhanceScan.setOnClickListener { cropAndEnhanceBitmap() }
        binding.btnRunOcr.setOnClickListener { runLocalOcr() }
        binding.btnRetakeScan.setOnClickListener { resetToCamera() }
        binding.btnSendScanToLaptop.setOnClickListener { uploadScanToLaptop() }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera()
        } else {
            requestCamPerm.launch(Manifest.permission.CAMERA)
        }
    }

    override fun onStart() {
        super.onStart()
        NavChrome.updateHeaderConnection(this, client.connectionState, client.connectionDetail)
    }

    override fun onDestroy() {
        uiScope.cancel()
        super.onDestroy()
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            val provider = future.get()
            val preview = Preview.Builder().build().also {
                it.surfaceProvider = binding.scanCameraPreview.surfaceProvider
            }
            imageCapture = ImageCapture.Builder().setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY).build()
            runCatching {
                provider.unbindAll()
                provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, imageCapture)
            }.onFailure { err ->
                binding.tvScanStatus.text = "Camera unavailable: ${err.message}"
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun capturePhoto() {
        val cap = imageCapture ?: run {
            Toast.makeText(this, "Camera is not ready yet.", Toast.LENGTH_SHORT).show()
            return
        }
        val tmp = File(cacheDir, "scan_${System.currentTimeMillis()}.jpg")
        val opts = ImageCapture.OutputFileOptions.Builder(tmp).build()
        cap.takePicture(opts, ContextCompat.getMainExecutor(this), object : ImageCapture.OnImageSavedCallback {
            override fun onImageSaved(outputFileResults: ImageCapture.OutputFileResults) {
                val bmp = BitmapFactory.decodeFile(tmp.absolutePath)
                tmp.delete()
                if (bmp != null) {
                    capturedBitmap = bmp
                    extractedOcrText = ""
                    binding.scanCameraPreview.visibility = View.GONE
                    binding.ivScanPreview.visibility = View.VISIBLE
                    binding.ivScanPreview.setImageBitmap(bmp)
                    binding.tvScanStatus.text = "Captured! Rotate, Crop/Clean, run local OCR, or Send to Laptop."
                }
            }

            override fun onError(exception: ImageCaptureException) {
                Toast.makeText(this@DocumentScannerActivity, "Capture failed: ${exception.message}", Toast.LENGTH_SHORT).show()
            }
        })
    }

    private fun resetToCamera() {
        capturedBitmap = null
        extractedOcrText = ""
        binding.ivScanPreview.visibility = View.GONE
        binding.scanCameraPreview.visibility = View.VISIBLE
        binding.tvOcrResult.text = "OCR Text: (optional, processed locally on phone)"
        binding.tvScanStatus.text = "Ready to capture document."
    }

    private fun rotateBitmap() {
        val bmp = capturedBitmap ?: return
        val m = Matrix().apply { postRotate(90f) }
        val rotated = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        capturedBitmap = rotated
        binding.ivScanPreview.setImageBitmap(rotated)
    }

    private fun cropAndEnhanceBitmap() {
        val bmp = capturedBitmap ?: return
        // Trim 5% outer margin to clean edge framing + apply high-contrast readability filter
        val marginX = (bmp.width * 0.05f).toInt()
        val marginY = (bmp.height * 0.05f).toInt()
        val cw = (bmp.width - 2 * marginX).coerceAtLeast(100)
        val ch = (bmp.height - 2 * marginY).coerceAtLeast(100)
        val cropped = Bitmap.createBitmap(bmp, marginX, marginY, cw, ch)

        val out = Bitmap.createBitmap(cw, ch, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        val contrast = 1.45f
        val translate = (-0.5f * contrast + 0.5f) * 255f
        val cm = ColorMatrix(
            floatArrayOf(
                contrast, 0f, 0f, 0f, translate,
                0f, contrast, 0f, 0f, translate,
                0f, 0f, contrast, 0f, translate,
                0f, 0f, 0f, 1f, 0f
            )
        )
        val sat = ColorMatrix().apply { setSaturation(0f) }
        cm.postConcat(sat)
        val paint = Paint().apply { colorFilter = ColorMatrixColorFilter(cm) }
        canvas.drawBitmap(cropped, 0f, 0f, paint)
        capturedBitmap = out
        binding.ivScanPreview.setImageBitmap(out)
        binding.tvScanStatus.text = "Applied margin crop & high-contrast document readability boost."
    }

    private fun runLocalOcr() {
        val bmp = capturedBitmap ?: run {
            Toast.makeText(this, "Capture a document first.", Toast.LENGTH_SHORT).show()
            return
        }
        binding.tvOcrResult.text = "Running on-device ML Kit OCR (no cloud upload)..."
        val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        recognizer.process(InputImage.fromBitmap(bmp, 0))
            .addOnSuccessListener { result ->
                extractedOcrText = result.text.trim()
                binding.tvOcrResult.text = if (extractedOcrText.isNotBlank()) {
                    "OCR (${extractedOcrText.length} chars): ${extractedOcrText.take(220)}"
                } else {
                    "OCR completed: no readable text detected."
                }
            }
            .addOnFailureListener { err ->
                binding.tvOcrResult.text = "OCR failed: ${err.message}"
            }
    }

    private fun uploadScanToLaptop() {
        val bmp = capturedBitmap ?: run {
            Toast.makeText(this, "Capture a document before sending.", Toast.LENGTH_SHORT).show()
            return
        }
        if (!store.isPaired()) {
            Toast.makeText(this, "Pair your APEX laptop first.", Toast.LENGTH_SHORT).show()
            return
        }
        val fmt = if (binding.rbFormatPdf.isChecked) "pdf" else "png"
        val fname = binding.etScanFilename.text.toString().trim()
        binding.btnSendScanToLaptop.isEnabled = false
        binding.tvScanStatus.text = "Encrypting & transferring scan securely to laptop..."

        uiScope.launch {
            val b64 = withContext(Dispatchers.Default) {
                val baos = ByteArrayOutputStream()
                bmp.compress(Bitmap.CompressFormat.PNG, 95, baos)
                Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
            }
            val res = withContext(Dispatchers.IO) {
                client.uploadScannedDocument(
                    filename = fname,
                    folder = "",
                    format = fmt,
                    imageBase64 = b64,
                    ocrText = extractedOcrText
                )
            }
            binding.btnSendScanToLaptop.isEnabled = true
            res.onSuccess { obj ->
                if (obj.optBoolean("ok", false)) {
                    val savedPath = obj.optString("path")
                    binding.tvScanStatus.text = "Saved on laptop: $savedPath"
                    Toast.makeText(this@DocumentScannerActivity, "Saved: ${obj.optString("filename")}", Toast.LENGTH_LONG).show()
                } else {
                    val err = obj.optString("error", "Upload rejected")
                    binding.tvScanStatus.text = "Upload failed: $err"
                }
            }.onFailure { err ->
                binding.tvScanStatus.text = "Transfer error: ${err.message}"
            }
        }
    }
}
