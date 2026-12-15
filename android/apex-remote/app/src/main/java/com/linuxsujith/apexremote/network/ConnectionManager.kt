package com.linuxsujith.apexremote.network

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Base64
import com.linuxsujith.apexremote.notifications.NotificationHelper
import com.linuxsujith.apexremote.storage.PairedLaptopConfig
import com.linuxsujith.apexremote.storage.SecureConfigStore
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class ConnectionManager(
    private val context: Context,
    private val store: SecureConfigStore,
    private val discovery: NetworkDiscovery
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()
    val pendingCommandTexts = ConcurrentHashMap<String, Pair<String, Long>>()

    @Volatile
    var listener: RemoteEventListener? = null

    @Volatile
    var cameraListener: CameraStreamListener? = null

    @Volatile
    private var ws: WebSocket? = null

    @Volatile
    private var activeRelayE2ee: Boolean = false

    @Volatile
    private var httpClient: OkHttpClient? = null

    private val relayPlainClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(45, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .pingInterval(20, TimeUnit.SECONDS)
            .build()
    }

    private val shouldRun = AtomicBoolean(false)
    private val networkCallbackRegistered = AtomicBoolean(false)
    private var reconnectAttempt = 0
    private var hostRotationIdx = 0

    @Volatile
    var isAppInForeground: Boolean = false

    @Volatile
    var transportMode: String = "LAN TLS"
        private set

    @Volatile
    var connectionState: ConnectionState = if (store.isPaired()) ConnectionState.DISCONNECTED else ConnectionState.NOT_PAIRED
        private set

    @Volatile
    var connectionDetail: String = if (store.isPaired()) "Disconnected" else "Not Paired"
        private set

    @Volatile
    var lastDiagnostic: DiagnosticReport? = null
        private set

    private fun registerNetworkCallbackOnce() {
        if (!networkCallbackRegistered.compareAndSet(false, true)) return
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return
        val req = NetworkRequest.Builder()
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        runCatching {
            cm.registerNetworkCallback(req, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    if (shouldRun.get() && connectionState != ConnectionState.CONNECTED) {
                        reconnectNow()
                    }
                }

                override fun onLost(network: Network) {
                    if (shouldRun.get() && !discovery.hasActiveNetwork()) {
                        notifyState(ConnectionState.DISCONNECTED, "Phone network offline")
                    }
                }
            })
        }
    }

    private fun notifyState(state: ConnectionState, detail: String) {
        connectionState = state
        connectionDetail = detail
        mainHandler.post { listener?.onConnectionStateChanged(state, detail) }
    }

    fun setTransientState(state: ConnectionState, detail: String) {
        if (connectionState == ConnectionState.CONNECTED && state != ConnectionState.CONNECTED) return
        notifyState(state, detail)
    }

    private fun getClient(cfg: PairedLaptopConfig): OkHttpClient {
        val current = httpClient
        if (current != null) return current
        return PinnedTlsClient.build(cfg.certSha256, cfg.spkiSha256).also { httpClient = it }
    }

    fun resetClient() {
        ws?.close(1000, "Reset")
        ws = null
        httpClient = null
    }

    fun pairWithQrJson(
        qrJson: String,
        onProgress: ((String) -> Unit)? = null
    ): Result<PairedLaptopConfig> {
        return runCatching {
            val parsed = QrPayloadParser.parseQrJson(qrJson)
            performPairRequest(
                host = parsed.host,
                hosts = parsed.hosts,
                httpsPort = parsed.httpsPort,
                wssPort = parsed.wssPort,
                laptopId = parsed.laptopId,
                laptopName = parsed.laptopName,
                certSha256 = parsed.certSha256,
                spkiSha256 = parsed.spkiSha256,
                laptopE2eePub = parsed.e2eePub,
                pairToken = parsed.pairToken,
                shortCode = parsed.shortCode,
                relayUrl = parsed.relayUrl,
                onProgress = onProgress
            )
        }.onFailure { err ->
            val diag = ConnectionDiagnostics.classifyThrowable(err, hasNetwork = discovery.hasActiveNetwork())
            lastDiagnostic = diag
            if (store.loadConfig() == null) {
                notifyState(ConnectionState.CONNECTION_FAILED, diag.title)
            }
        }
    }

    fun pairWithShortCode(
        shortCodeInput: String,
        manualHost: String = "",
        manualPort: Int = 8765,
        manualRelayUrl: String = "",
        onProgress: ((String) -> Unit)? = null
    ): Result<PairedLaptopConfig> {
        return runCatching {
            val code = QrPayloadParser.normalizeShortCode(shortCodeInput)
            if (code.length < 4) error("Invalid pairing code: enter the 6-digit APX code shown on your laptop.")

            val cleanManualHost = manualHost.trim()
            if (cleanManualHost.isNotBlank()) {
                if (QrPayloadParser.isLoopbackOrUnspecified(cleanManualHost)) {
                    error("Do not use localhost as the laptop IP. Enter your laptop's Wi-Fi LAN IP.")
                }
                onProgress?.invoke("Probing $cleanManualHost:$manualPort...")
                val identity = PinnedTlsClient.probeLeafIdentity(cleanManualHost, manualPort)
                val pinnedClient = PinnedTlsClient.build(identity.certSha256, identity.spkiSha256)
                val infoReq = Request.Builder()
                    .url("https://${PinnedTlsClient.formatUrlHost(cleanManualHost)}:$manualPort/api/v1/pair/info")
                    .get()
                    .build()
                val infoObj = pinnedClient.newCall(infoReq).execute().use { resp ->
                    JSONObject(resp.body?.string() ?: "{}")
                }
                if (infoObj.optString("app") != "APEX_REMOTE") {
                    error("Target endpoint at $cleanManualHost:$manualPort is not an APEX Remote laptop.")
                }
                val serverSpki = infoObj.optString("spki_sha256", "").lowercase(Locale.US)
                if (serverSpki.isNotBlank() && identity.spkiSha256.isNotBlank() && serverSpki != identity.spkiSha256.lowercase(Locale.US)) {
                    error("TLS SPKI public key mismatch on manual host.")
                }
                val hostsList = mutableListOf(cleanManualHost)
                val hostsArr = infoObj.optJSONArray("hosts")
                if (hostsArr != null) {
                    for (i in 0 until hostsArr.length()) {
                        val h = hostsArr.optString(i).trim()
                        if (h.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(h) && h !in hostsList) hostsList.add(h)
                    }
                }
                return@runCatching performPairRequest(
                    host = cleanManualHost,
                    hosts = hostsList,
                    httpsPort = infoObj.optInt("https_port", manualPort),
                    wssPort = infoObj.optInt("wss_port", 8766),
                    laptopId = infoObj.getString("laptop_id"),
                    laptopName = infoObj.optString("laptop_name", "APEX Laptop"),
                    certSha256 = identity.certSha256,
                    spkiSha256 = identity.spkiSha256.ifBlank { serverSpki },
                    laptopE2eePub = infoObj.optString("e2ee_pub", ""),
                    pairToken = "",
                    shortCode = code,
                    relayUrl = infoObj.optString("relay_url", manualRelayUrl),
                    onProgress = onProgress
                )
            }

            onProgress?.invoke("Searching local network for APEX laptop...")
            notifyState(ConnectionState.SEARCHING, "Searching for devices on LAN...")
            val discoveredList = discovery.discoverLaptopsOnLan(shortCode = code)
            val discovered = discoveredList.firstOrNull()
            if (discovered != null) {
                return@runCatching performPairRequest(
                    host = discovered.host,
                    hosts = discovered.hosts,
                    httpsPort = discovered.httpsPort,
                    wssPort = discovered.wssPort,
                    laptopId = discovered.laptopId,
                    laptopName = discovered.laptopName,
                    certSha256 = discovered.certSha256,
                    spkiSha256 = discovered.spkiSha256,
                    laptopE2eePub = discovered.e2eePub,
                    pairToken = "",
                    shortCode = code,
                    relayUrl = discovered.relayUrl.ifBlank { manualRelayUrl },
                    onProgress = onProgress
                )
            }

            val cleanRelay = manualRelayUrl.trim()
            if (cleanRelay.startsWith("wss://")) {
                onProgress?.invoke("LAN unreachable — looking up pairing code via WSS relay...")
                val meta = lookupPairingOnRelay(cleanRelay, code)
                return@runCatching performPairRequest(
                    host = "",
                    hosts = emptyList(),
                    httpsPort = 8765,
                    wssPort = 8766,
                    laptopId = meta.getString("laptop_id"),
                    laptopName = meta.optString("laptop_name", "APEX Laptop"),
                    certSha256 = meta.optString("cert_sha256", ""),
                    spkiSha256 = meta.optString("spki_sha256", ""),
                    laptopE2eePub = meta.optString("e2ee_pub", ""),
                    pairToken = "",
                    shortCode = code,
                    relayUrl = cleanRelay,
                    onProgress = onProgress
                )
            }

            error("Could not auto-discover your APEX laptop on Wi-Fi. Scan the QR code, enter Laptop IP + Port, or enter your WSS Relay URL.")
        }.onFailure { err ->
            val diag = ConnectionDiagnostics.classifyThrowable(
                err,
                hasNetwork = discovery.hasActiveNetwork(),
                hasRelay = manualRelayUrl.startsWith("wss://")
            )
            lastDiagnostic = diag
            if (store.loadConfig() == null) {
                notifyState(ConnectionState.CONNECTION_FAILED, diag.title)
            }
        }
    }

    private fun lookupPairingOnRelay(relayUrl: String, shortCode: String): JSONObject {
        val normCode = QrPayloadParser.normalizeShortCode(shortCode)
        val codeHash = MessageDigest.getInstance("SHA-256")
            .digest(normCode.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        val future = CompletableFuture<JSONObject>()
        val reqId = "pl_${UUID.randomUUID().toString().replace("-", "").take(10)}"
        val socket = relayPlainClient.newWebSocket(Request.Builder().url(relayUrl).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(
                    JSONObject()
                        .put("type", "pair_lookup")
                        .put("request_id", reqId)
                        .put("short_code_hash", codeHash)
                        .toString()
                )
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val obj = runCatching { JSONObject(text) }.getOrNull() ?: return
                if (obj.optString("type") == "pair_lookup_result" && obj.optString("request_id") == reqId) {
                    future.complete(obj)
                    webSocket.close(1000, "Done")
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!future.isDone) future.completeExceptionally(t)
            }
        })
        val res = try {
            future.get(12, TimeUnit.SECONDS)
        } finally {
            socket.close(1000, "Cleanup")
        }
        if (!res.optBoolean("ok", false)) {
            throw IllegalStateException(res.optString("error", "Relay pairing lookup failed."))
        }
        return res
    }

    private fun performPairRequest(
        host: String,
        hosts: List<String>,
        httpsPort: Int,
        wssPort: Int,
        laptopId: String,
        laptopName: String,
        certSha256: String,
        spkiSha256: String,
        laptopE2eePub: String,
        pairToken: String,
        shortCode: String,
        relayUrl: String = "",
        onProgress: ((String) -> Unit)? = null
    ): PairedLaptopConfig {
        val cleanHosts = hosts.map { it.trim() }.filter { it.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(it) }.distinct()
        notifyState(ConnectionState.PAIRING, "Pairing with $laptopName...")
        val client = PinnedTlsClient.build(certSha256, spkiSha256, connectTimeoutSec = 5)
        val (_, devPubB64) = store.getOrCreateDeviceE2eeKeyPair()
        val deviceName = "${Build.MANUFACTURER} ${Build.MODEL}".trim().ifBlank { "Android Phone" }
        val bodyObj = JSONObject()
            .put("pair_token", pairToken)
            .put("short_code", shortCode)
            .put("device_name", deviceName)
            .put("device_model", Build.MODEL ?: "Android")
            .put("device_e2ee_pub", devPubB64)
            .put("async_approval", true)
        val bodyJson = bodyObj.toString()

        var usedRelayForPair = false
        var activeHost = host
        var pairRespObj: JSONObject? = null
        var lastError: Throwable? = null

        if (cleanHosts.isNotEmpty()) {
            onProgress?.invoke("Testing reachable endpoints for $laptopName...")
            val fastest = discovery.findFastestReachableHost(cleanHosts, httpsPort, certSha256, spkiSha256)
            val orderedHosts = if (fastest != null) listOf(fastest) + cleanHosts.filter { it != fastest } else cleanHosts

            for (candidateHost in orderedHosts) {
                try {
                    val req = Request.Builder()
                        .url("https://${PinnedTlsClient.formatUrlHost(candidateHost)}:$httpsPort/api/v1/pair")
                        .post(bodyJson.toRequestBody(jsonMedia))
                        .build()
                    client.newCall(req).execute().use { resp ->
                        val raw = resp.body?.string() ?: "{}"
                        val res = JSONObject(raw)
                        if (!resp.isSuccessful || !res.optBoolean("ok", false)) {
                            throw IllegalStateException(res.optString("error", "Pairing rejected (HTTP ${resp.code})"))
                        }
                        activeHost = candidateHost
                        pairRespObj = res
                    }
                    break
                } catch (e: IllegalStateException) {
                    throw e
                } catch (e: Exception) {
                    lastError = e
                }
            }
        }

        // Cross-network fallback via E2EE WSS relay
        if (pairRespObj == null && relayUrl.startsWith("wss://")) {
            onProgress?.invoke("LAN unreachable — pairing securely via E2EE WSS relay...")
            val relayRes = executeRelayRpc(
                relayUrl = relayUrl,
                laptopId = laptopId,
                laptopE2eePub = laptopE2eePub,
                method = "POST",
                path = "/api/v1/pair",
                headers = emptyMap(),
                body = bodyObj
            )
            val status = relayRes.optInt("status", 500)
            val body = relayRes.optJSONObject("body") ?: JSONObject()
            if (status !in 200..299 || !body.optBoolean("ok", false)) {
                throw IllegalStateException(body.optString("error", "Relay pairing failed (HTTP $status)"))
            }
            usedRelayForPair = true
            pairRespObj = body
        }

        val initialRes = pairRespObj
            ?: throw IllegalStateException(
                "Could not reach $laptopName at ${cleanHosts.joinToString()} ($httpsPort). " +
                    "Verify same Wi-Fi and firewall ports $httpsPort/$wssPort. (${lastError?.message ?: "timeout"})"
            )

        val finalCreds: JSONObject = if (initialRes.optString("status") == "pending_approval") {
            val reqId = initialRes.getString("request_id")
            val pollSecret = initialRes.getString("poll_secret")
            notifyState(ConnectionState.WAITING_FOR_APPROVAL, "Waiting for approval on $laptopName...")
            onProgress?.invoke("Waiting for approval on $laptopName...")
            pollForPairingApproval(
                client = client,
                host = activeHost,
                httpsPort = httpsPort,
                relayUrl = relayUrl,
                laptopId = laptopId,
                laptopE2eePub = laptopE2eePub,
                useRelay = usedRelayForPair,
                requestId = reqId,
                pollSecret = pollSecret,
                onProgress = onProgress
            )
        } else {
            initialRes
        }

        val resolvedSpki = finalCreds.optString("spki_sha256", spkiSha256).ifBlank { spkiSha256 }
        val resolvedE2ee = finalCreds.optString("e2ee_pub", laptopE2eePub).ifBlank { laptopE2eePub }
        val cfg = PairedLaptopConfig(
            host = activeHost.ifBlank { cleanHosts.firstOrNull() ?: "" },
            hosts = cleanHosts,
            httpsPort = httpsPort,
            wssPort = wssPort,
            laptopId = laptopId,
            laptopName = finalCreds.optString("laptop_name", laptopName),
            certSha256 = certSha256,
            deviceId = finalCreds.getString("device_id"),
            authToken = finalCreds.getString("auth_token"),
            sessionExpiresAt = finalCreds.optString("session_expires_at", ""),
            relayUrl = relayUrl,
            spkiSha256 = resolvedSpki,
            laptopE2eePub = resolvedE2ee
        )

        // Verify authenticated communication BEFORE committing & reporting pairing success
        onProgress?.invoke("Verifying encrypted authenticated channel...")
        val verified = verifyAuthenticatedChannel(cfg, client, usedRelayForPair)
        if (!verified) {
            throw IllegalStateException("Authentication verification failed after pairing approval.")
        }

        store.saveConfig(cfg)
        httpClient = client
        lastDiagnostic = null
        return cfg
    }

    private fun verifyAuthenticatedChannel(
        cfg: PairedLaptopConfig,
        client: OkHttpClient,
        preferRelay: Boolean
    ): Boolean {
        if (!preferRelay && cfg.host.isNotBlank()) {
            val okLan = runCatching {
                val req = Request.Builder()
                    .url("https://${PinnedTlsClient.formatUrlHost(cfg.host)}:${cfg.httpsPort}/api/v1/pair/confirm")
                    .header("Authorization", "Bearer ${cfg.authToken}")
                    .header("X-Device-ID", cfg.deviceId)
                    .post("{}".toRequestBody(jsonMedia))
                    .build()
                client.newCall(req).execute().use { resp ->
                    val obj = JSONObject(resp.body?.string() ?: "{}")
                    resp.isSuccessful && obj.optBoolean("ok", false)
                }
            }.getOrDefault(false)
            if (okLan) return true
        }
        if (cfg.relayUrl.startsWith("wss://")) {
            val relayResp = runCatching {
                executeRelayRpc(
                    relayUrl = cfg.relayUrl,
                    laptopId = cfg.laptopId,
                    laptopE2eePub = cfg.laptopE2eePub,
                    method = "POST",
                    path = "/api/v1/pair/confirm",
                    headers = mapOf(
                        "Authorization" to "Bearer ${cfg.authToken}",
                        "X-Device-ID" to cfg.deviceId
                    ),
                    body = JSONObject()
                )
            }.getOrNull() ?: return false
            val st = relayResp.optInt("status", 500)
            val body = relayResp.optJSONObject("body") ?: JSONObject()
            return st in 200..299 && body.optBoolean("ok", false)
        }
        return false
    }

    private fun pollForPairingApproval(
        client: OkHttpClient,
        host: String,
        httpsPort: Int,
        relayUrl: String,
        laptopId: String,
        laptopE2eePub: String,
        useRelay: Boolean,
        requestId: String,
        pollSecret: String,
        onProgress: ((String) -> Unit)? = null
    ): JSONObject {
        val deadlineMs = System.currentTimeMillis() + 92_000L
        while (System.currentTimeMillis() < deadlineMs) {
            Thread.sleep(750)
            val path = "/api/v1/pair/status?request_id=$requestId&poll_secret=$pollSecret"
            val obj = if (useRelay && relayUrl.startsWith("wss://")) {
                val r = executeRelayRpc(relayUrl, laptopId, laptopE2eePub, "GET", path, emptyMap(), null)
                r.optJSONObject("body") ?: JSONObject()
            } else {
                val req = Request.Builder()
                    .url("https://${PinnedTlsClient.formatUrlHost(host)}:$httpsPort$path")
                    .get()
                    .build()
                client.newCall(req).execute().use { resp -> JSONObject(resp.body?.string() ?: "{}") }
            }

            when (obj.optString("status")) {
                "pending_approval" -> {
                    val remSec = maxOf(0, obj.optInt("expires_in_sec", 0))
                    onProgress?.invoke("Approve pairing on laptop (${remSec}s remaining)...")
                }
                "approved" -> return obj
                "declined" -> throw IllegalStateException(obj.optString("error", "Pairing request was declined on the laptop."))
                "cancelled" -> throw IllegalStateException(obj.optString("error", "Pairing session was cancelled on the laptop."))
                "expired", "unknown", "unauthorized" ->
                    throw IllegalStateException(obj.optString("error", "Pairing approval expired. Generate a fresh QR code."))
            }
        }
        throw IllegalStateException("Timed out waiting for approval on laptop. Generate a fresh QR code and approve promptly.")
    }

    fun discoverLaptopOnLan(expectedLaptopId: String, expectedCertSha256: String, expectedSpkiSha256: String = ""): Boolean {
        val candidates = discovery.discoverLaptopsOnLan(expectedLaptopId = expectedLaptopId)
        val match = candidates.firstOrNull { d ->
            val lidOk = d.laptopId == expectedLaptopId
            val spkiOk = expectedSpkiSha256.isNotBlank() && d.spkiSha256.equals(expectedSpkiSha256, ignoreCase = true)
            val certOk = expectedCertSha256.isNotBlank() && d.certSha256.equals(expectedCertSha256, ignoreCase = true)
            lidOk && (spkiOk || certOk)
        } ?: return false
        store.updateHostAndPorts(match.host, match.httpsPort, match.wssPort, match.hosts)
        return true
    }

    private fun executeRelayRpc(
        relayUrl: String,
        laptopId: String,
        laptopE2eePub: String,
        method: String,
        path: String,
        headers: Map<String, String>,
        body: JSONObject?
    ): JSONObject {
        val future = CompletableFuture<JSONObject>()
        val reqId = "rpc_${UUID.randomUUID().toString().replace("-", "").take(12)}"
        val (devPrivB64, devPubB64) = store.getOrCreateDeviceE2eeKeyPair()
        val useE2ee = laptopE2eePub.isNotBlank()

        val req = Request.Builder().url(relayUrl).build()
        val socket = relayPlainClient.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val frame = JSONObject()
                    .put("type", "relay_rpc")
                    .put("request_id", reqId)
                    .put("laptop_id", laptopId)
                if (useE2ee) {
                    val inner = JSONObject()
                        .put("method", method)
                        .put("path", path)
                        .put("headers", JSONObject(headers))
                        .put("body", body ?: JSONObject())
                    val env = EndToEndCrypto.encryptJson(
                        inner,
                        privateKeyB64 = devPrivB64,
                        publicKeyB64 = devPubB64,
                        peerPublicB64 = laptopE2eePub,
                        aad = "$laptopId:$reqId"
                    )
                    frame.put("e2ee", env)
                } else {
                    frame.put("method", method)
                        .put("path", path)
                        .put("headers", JSONObject(headers))
                        .put("body", body ?: JSONObject())
                }
                webSocket.send(frame.toString())
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val obj = runCatching { JSONObject(text) }.getOrNull() ?: return
                if (obj.optString("type") == "relay_rpc_response" && obj.optString("request_id") == reqId) {
                    if (obj.has("e2ee")) {
                        val decrypted = runCatching {
                            EndToEndCrypto.decryptJson(obj.getJSONObject("e2ee"), devPrivB64, laptopE2eePub.ifBlank { null })
                        }.getOrElse { err ->
                            JSONObject().put("status", 500).put("body", JSONObject().put("ok", false).put("error", err.message))
                        }
                        future.complete(decrypted)
                    } else {
                        future.complete(obj)
                    }
                    webSocket.close(1000, "Done")
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!future.isDone) future.completeExceptionally(t)
            }
        })
        return try {
            future.get(20, TimeUnit.SECONDS)
        } finally {
            socket.close(1000, "Cleanup")
        }
    }

    fun executeAuthenticatedApi(
        cfg: PairedLaptopConfig,
        method: String,
        path: String,
        body: JSONObject? = null
    ): JSONObject {
        val client = getClient(cfg)
        var lastErr: Throwable? = null
        val candidates = (listOf(cfg.host) + cfg.hosts)
            .map { it.trim() }
            .filter { it.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(it) }
            .distinct()

        for (h in candidates) {
            try {
                val builder = Request.Builder()
                    .url("https://${PinnedTlsClient.formatUrlHost(h)}:${cfg.httpsPort}$path")
                    .header("Authorization", "Bearer ${cfg.authToken}")
                    .header("X-Device-ID", cfg.deviceId)
                if (method == "POST") {
                    builder.post((body?.toString() ?: "{}").toRequestBody(jsonMedia))
                } else {
                    builder.get()
                }
                client.newCall(builder.build()).execute().use { resp ->
                    val raw = resp.body?.string() ?: "{}"
                    val obj = JSONObject(raw)
                    if (h != cfg.host) {
                        store.updateHostAndPorts(h, cfg.httpsPort, cfg.wssPort)
                    }
                    if (!resp.isSuccessful) {
                        throw IllegalStateException(obj.optString("error", "HTTP ${resp.code}"))
                    }
                    lastDiagnostic = null
                    return obj
                }
            } catch (e: IllegalStateException) {
                lastDiagnostic = ConnectionDiagnostics.classifyThrowable(e, discovery.hasActiveNetwork(), cfg.relayUrl.startsWith("wss://"))
                throw e
            } catch (e: Exception) {
                lastErr = e
            }
        }

        if (cfg.relayUrl.startsWith("wss://")) {
            val relayResp = executeRelayRpc(
                relayUrl = cfg.relayUrl,
                laptopId = cfg.laptopId,
                laptopE2eePub = cfg.laptopE2eePub,
                method = method,
                path = path,
                headers = mapOf(
                    "Authorization" to "Bearer ${cfg.authToken}",
                    "X-Device-ID" to cfg.deviceId
                ),
                body = body
            )
            val status = relayResp.optInt("status", 500)
            val respBody = relayResp.optJSONObject("body") ?: JSONObject()
            if (status !in 200..299) {
                val ex = IllegalStateException(respBody.optString("error", "Relay HTTP $status"))
                lastDiagnostic = ConnectionDiagnostics.classifyThrowable(ex, discovery.hasActiveNetwork(), true)
                throw ex
            }
            lastDiagnostic = null
            return respBody
        }

        val errToThrow = IllegalStateException(lastErr?.message ?: "Laptop unreachable on LAN and no relay configured.")
        lastDiagnostic = ConnectionDiagnostics.classifyThrowable(lastErr ?: errToThrow, discovery.hasActiveNetwork(), false)
        throw errToThrow
    }

    fun startConnecting() {
        registerNetworkCallbackOnce()
        val cfg = store.loadConfig()
        if (cfg == null) {
            notifyState(ConnectionState.NOT_PAIRED, "Not Paired")
            return
        }
        if (connectionState == ConnectionState.CONNECTED && ws != null) {
            notifyState(ConnectionState.CONNECTED, "Connected · ${cfg.laptopName} ($transportMode)")
            return
        }
        shouldRun.set(true)
        reconnectAttempt = 0
        openWebSocket()
    }

    fun stopConnecting() {
        shouldRun.set(false)
        ws?.close(1000, "Client closing")
        ws = null
        if (store.isPaired()) {
            notifyState(ConnectionState.DISCONNECTED, "Disconnected")
        } else {
            notifyState(ConnectionState.NOT_PAIRED, "No devices connected")
        }
    }

    fun reconnectNow() {
        ws?.close(1000, "Reconnect requested")
        ws = null
        reconnectAttempt = 0
        startConnecting()
    }

    private fun openWebSocket() {
        val cfg = store.loadConfig() ?: run {
            notifyState(ConnectionState.NOT_PAIRED, "Not Paired")
            return
        }
        if (!shouldRun.get()) return
        notifyState(
            if (reconnectAttempt == 0) ConnectionState.CONNECTING else ConnectionState.RECONNECTING,
            if (reconnectAttempt == 0) "Connecting to ${cfg.laptopName}..." else "Reconnecting..."
        )

        val candidateHosts = (listOf(cfg.host) + cfg.hosts)
            .map { it.trim() }
            .filter { it.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(it) }
            .distinct()
        val useRelay = (candidateHosts.isEmpty() || reconnectAttempt >= candidateHosts.size) && cfg.relayUrl.startsWith("wss://")
        val selectedHost = if (candidateHosts.isNotEmpty()) {
            candidateHosts[hostRotationIdx % candidateHosts.size]
        } else {
            cfg.host
        }
        transportMode = if (useRelay) {
            if (cfg.laptopE2eePub.isNotBlank()) "WSS Relay (E2EE)" else "WSS Relay"
        } else {
            "LAN TLS"
        }
        activeRelayE2ee = useRelay && cfg.laptopE2eePub.isNotBlank()

        val targetUrl = if (useRelay) {
            cfg.relayUrl
        } else {
            "wss://${PinnedTlsClient.formatUrlHost(selectedHost)}:${cfg.wssPort}/"
        }
        val client = if (useRelay) relayPlainClient else getClient(cfg)
        val reqBuilder = Request.Builder().url(targetUrl)
        if (!useRelay) {
            reqBuilder
                .header("Authorization", "Bearer ${cfg.authToken}")
                .header("X-Device-ID", cfg.deviceId)
                .header("X-Laptop-ID", cfg.laptopId)
        }

        val (devPrivB64, devPubB64) = store.getOrCreateDeviceE2eeKeyPair()

        ws = client.newWebSocket(reqBuilder.build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                if (useRelay) {
                    val frame = JSONObject()
                        .put("type", "mobile_ws_open")
                        .put("laptop_id", cfg.laptopId)
                        .put("device_id", cfg.deviceId)
                    if (activeRelayE2ee) {
                        val inner = JSONObject()
                            .put("device_id", cfg.deviceId)
                            .put("auth_token", cfg.authToken)
                        frame.put(
                            "e2ee",
                            EndToEndCrypto.encryptJson(
                                inner,
                                privateKeyB64 = devPrivB64,
                                publicKeyB64 = devPubB64,
                                peerPublicB64 = cfg.laptopE2eePub
                            )
                        )
                    } else {
                        frame.put("auth_token", cfg.authToken)
                    }
                    webSocket.send(frame.toString())
                }
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val obj = runCatching { JSONObject(text) }.getOrNull() ?: return
                val decoded = if (obj.has("e2ee")) {
                    runCatching {
                        EndToEndCrypto.decryptJson(obj.getJSONObject("e2ee"), devPrivB64, cfg.laptopE2eePub.ifBlank { null })
                    }.getOrNull() ?: return
                } else {
                    obj
                }
                handleWsFrame(decoded, webSocket, cfg)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (code == 4001 || code == 4003) {
                    store.clearPairing()
                    shouldRun.set(false)
                    notifyState(ConnectionState.NOT_PAIRED, "Session revoked or expired")
                    NotificationHelper.showConnectionEvent(context, store, connected = false, laptopName = cfg.laptopName, detail = "Session revoked or expired")
                    return
                }
                if (connectionState == ConnectionState.CONNECTED) {
                    NotificationHelper.showConnectionEvent(context, store, connected = false, laptopName = cfg.laptopName, detail = "Connection lost")
                }
                notifyState(ConnectionState.DISCONNECTED, "Disconnected")
                scheduleReconnect()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                hostRotationIdx += 1
                val diag = ConnectionDiagnostics.classifyThrowable(t, discovery.hasActiveNetwork(), cfg.relayUrl.startsWith("wss://"))
                lastDiagnostic = diag
                if (connectionState == ConnectionState.CONNECTED) {
                    NotificationHelper.showConnectionEvent(context, store, connected = false, laptopName = cfg.laptopName, detail = t.javaClass.simpleName)
                }
                val nextState = when (diag.code) {
                    ConnectionDiagnostics.AUTHENTICATION_FAILURE,
                    ConnectionDiagnostics.INVALID_PAIRING_TOKEN,
                    ConnectionDiagnostics.EXPIRED_PAIRING_SESSION -> ConnectionState.CONNECTION_FAILED
                    else -> if (!discovery.hasActiveNetwork() || diag.code == ConnectionDiagnostics.LAPTOP_SERVICE_UNAVAILABLE) {
                        ConnectionState.DEVICE_UNAVAILABLE
                    } else {
                        ConnectionState.CONNECTION_FAILED
                    }
                }
                notifyState(nextState, "${diag.title}")
                scheduleReconnect()
            }
        })
    }

    fun sendWsFrame(frame: JSONObject): Boolean {
        val activeWs = ws ?: return false
        if (connectionState != ConnectionState.CONNECTED) return false
        val cfg = store.loadConfig()
        val payloadStr = if (activeRelayE2ee && cfg != null && cfg.laptopE2eePub.isNotBlank()) {
            val (devPrivB64, devPubB64) = store.getOrCreateDeviceE2eeKeyPair()
            val env = EndToEndCrypto.encryptJson(
                frame,
                privateKeyB64 = devPrivB64,
                publicKeyB64 = devPubB64,
                peerPublicB64 = cfg.laptopE2eePub
            )
            JSONObject().put("e2ee", env).toString()
        } else {
            frame.toString()
        }
        return activeWs.send(payloadStr)
    }

    private fun scheduleReconnect() {
        if (!shouldRun.get()) return
        val cfg = store.loadConfig() ?: return
        reconnectAttempt += 1
        val delayMs = minOf(25_000L, 1_500L * (1L shl minOf(4, reconnectAttempt - 1)))
        scope.launch {
            delay(delayMs)
            if (!shouldRun.get()) return@launch
            if (reconnectAttempt >= 1) {
                discoverLaptopOnLan(cfg.laptopId, cfg.certSha256, cfg.spkiSha256)
            }
            openWebSocket()
        }
    }

    private fun handleWsFrame(obj: JSONObject, socket: WebSocket, cfg: PairedLaptopConfig) {
        when (obj.optString("type")) {
            "connected" -> {
                val wasConnected = connectionState == ConnectionState.CONNECTED
                reconnectAttempt = 0
                lastDiagnostic = null
                val name = obj.optString("laptop_name", cfg.laptopName)
                val tr = obj.optString("transport", "")
                if (tr == "wss_relay") {
                    transportMode = if (obj.optBoolean("e2ee", activeRelayE2ee)) "WSS Relay (E2EE)" else "WSS Relay"
                } else if (tr == "lan_wss") {
                    transportMode = "LAN TLS"
                }
                val nowLabel = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(Date())
                store.saveLastConnectedAt(nowLabel)
                notifyState(ConnectionState.CONNECTED, "Connected · $name ($transportMode)")
                if (!wasConnected && !isAppInForeground) {
                    NotificationHelper.showConnectionEvent(context, store, connected = true, laptopName = name, detail = transportMode)
                }
            }
            "network_updated" -> {
                val newHost = obj.optString("host", "").trim()
                val arr = obj.optJSONArray("hosts")
                val newHosts = mutableListOf<String>()
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val h = arr.optString(i).trim()
                        if (h.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(h)) newHosts.add(h)
                    }
                }
                if (newHost.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(newHost)) {
                    store.updateHostAndPorts(
                        newHost,
                        obj.optInt("https_port", cfg.httpsPort),
                        obj.optInt("wss_port", cfg.wssPort),
                        newHosts
                    )
                }
            }
            "auth_error" -> {
                val err = obj.optString("error", "Authentication rejected")
                store.clearPairing()
                shouldRun.set(false)
                socket.close(4001, "Unauthorized")
                notifyState(ConnectionState.NOT_PAIRED, err)
            }
            "command_status" -> {
                val cid = obj.optString("command_id", "")
                val st = obj.optString("status", "")
                val msg = obj.optString("message", st)
                mainHandler.post { listener?.onCommandStatus(cid, st, msg) }
            }
            "command_result" -> {
                val cid = obj.optString("command_id", "")
                val ok = obj.optBoolean("ok", false)
                val st = obj.optString("status", if (ok) "completed" else "failed")
                val resp = obj.optString("response", "")
                val err = if (obj.has("error") && !obj.isNull("error")) obj.optString("error") else null
                val meta = pendingCommandTexts.remove(cid)
                val cmdText = meta?.first ?: cid
                val elapsed = if (meta != null) maxOf(0L, System.currentTimeMillis() - meta.second) else 0L
                val nowStr = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(Date())
                store.recordCommand(
                    commandId = cid,
                    commandText = cmdText,
                    status = st,
                    resultText = if (ok) resp else (err ?: resp),
                    createdAt = nowStr,
                    durationMs = elapsed
                )
                if (!isAppInForeground) {
                    NotificationHelper.showCommandResultNotification(
                        context = context,
                        store = store,
                        commandId = cid,
                        commandText = cmdText,
                        ok = ok,
                        responseText = if (ok) resp else (err ?: "Failed")
                    )
                }
                mainHandler.post { listener?.onCommandResult(cid, ok, st, resp, err) }
            }
            "confirmation_required" -> {
                val confirmId = obj.optString("confirm_id", "")
                val cid = obj.optString("command_id", "")
                val action = obj.optString("action", "")
                val level = obj.optInt("level", 2)
                val msg = obj.optString("message", "Confirm laptop action: $action")
                mainHandler.post { listener?.onConfirmationRequired(confirmId, cid, action, level, msg) }
            }
            "health_alert" -> {
                val alert = obj.optJSONObject("alert") ?: return
                NotificationHelper.showHealthAlert(context, store, alert)
                mainHandler.post { listener?.onHealthAlert(alert) }
            }
            "pending_alerts" -> {
                val arr = obj.optJSONArray("alerts") ?: return
                val ackIds = JSONArray()
                for (i in 0 until arr.length()) {
                    val alert = arr.optJSONObject(i) ?: continue
                    NotificationHelper.showHealthAlert(context, store, alert)
                    val aid = alert.optString("alert_id", "")
                    if (aid.isNotBlank()) ackIds.put(aid)
                    mainHandler.post { listener?.onHealthAlert(alert) }
                }
                if (ackIds.length() > 0) {
                    sendWsFrame(JSONObject().put("type", "ack_alerts").put("alert_ids", ackIds))
                }
            }
            "camera_status" -> {
                val ok = obj.optBoolean("ok", false)
                val camName = obj.optString("camera_name", "Laptop Camera")
                val qual = obj.optString("quality", "medium")
                val err = obj.optString("error", "")
                if (ok) {
                    NotificationHelper.showCameraEvent(context, store, active = true, cameraName = camName)
                }
                if (!ok && err.isNotBlank()) {
                    mainHandler.post { cameraListener?.onCameraError(err) }
                } else {
                    mainHandler.post {
                        cameraListener?.onCameraStatus(ok, camName, qual, if (ok) "Live stream active" else err)
                    }
                }
            }
            "camera_frame" -> {
                val b64 = obj.optString("image_base64", "")
                if (b64.isNotBlank()) {
                    val bytes = runCatching { Base64.decode(b64, Base64.DEFAULT) }.getOrNull()
                    if (bytes != null) {
                        val w = obj.optInt("width", 640)
                        val h = obj.optInt("height", 480)
                        val camName = obj.optString("camera_name", "Laptop Camera")
                        val qual = obj.optString("quality", "medium")
                        mainHandler.post { cameraListener?.onCameraFrame(bytes, w, h, camName, qual) }
                    }
                }
            }
            "camera_error" -> {
                val err = obj.optString("error", "Camera streaming error")
                mainHandler.post { cameraListener?.onCameraError(err) }
            }
            "camera_stopped" -> {
                val reason = obj.optString("reason", "Stopped")
                NotificationHelper.showCameraEvent(context, store, active = false, cameraName = "Laptop Camera")
                mainHandler.post { cameraListener?.onCameraStopped(reason) }
            }
        }
    }

    fun diagnoseCurrentConnection(): DiagnosticReport {
        val cfg = store.loadConfig()
        if (!discovery.hasActiveNetwork()) {
            return DiagnosticReport(
                code = ConnectionDiagnostics.INTERNET_UNAVAILABLE,
                title = "No Active Network",
                explanation = "Android has no active Wi-Fi or cellular network.",
                correctiveAction = "Enable Wi-Fi or mobile data and retry."
            )
        }
        if (cfg == null) {
            return DiagnosticReport(
                code = ConnectionDiagnostics.INVALID_PAIRING_TOKEN,
                title = "Not Paired",
                explanation = "No laptop pairing credentials are stored on this phone.",
                correctiveAction = "Scan your laptop's QR code or enter the pairing code."
            )
        }
        if (connectionState == ConnectionState.CONNECTED) {
            return DiagnosticReport(
                code = "OK",
                title = "Connected ($transportMode)",
                explanation = "Connected to ${cfg.laptopName} with verified TLS/E2EE credentials.",
                correctiveAction = "No action needed."
            )
        }
        lastDiagnostic?.let { return it }
        return DiagnosticReport(
            code = ConnectionDiagnostics.LAPTOP_SERVICE_UNAVAILABLE,
            title = "Laptop Currently Offline",
            explanation = "Could not connect to ${cfg.laptopName} on ${cfg.hosts.joinToString()}:${cfg.httpsPort}.",
            correctiveAction = "Ensure APEX Desktop is running on your laptop, share Wi-Fi, or configure a WSS Relay."
        )
    }
}
