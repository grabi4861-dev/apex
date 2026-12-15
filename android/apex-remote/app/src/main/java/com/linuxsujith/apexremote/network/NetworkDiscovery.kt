package com.linuxsujith.apexremote.network

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.util.concurrent.Callable
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

data class DiscoveredLaptop(
    val host: String,
    val hosts: List<String>,
    val httpsPort: Int,
    val wssPort: Int,
    val laptopId: String,
    val laptopName: String,
    val certSha256: String,
    val spkiSha256: String = "",
    val e2eePub: String = "",
    val relayUrl: String = ""
)

class NetworkDiscovery(private val context: Context) {

    fun hasActiveNetwork(): Boolean {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return true
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
    }

    fun isOnWifiOrEthernet(): Boolean {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return true
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
    }

    fun describeNetworkStatus(): String {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return "Unknown"
        val net = cm.activeNetwork ?: return "Offline (No Network)"
        val caps = cm.getNetworkCapabilities(net) ?: return "Offline (No Network)"
        val hasNet = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
        return when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi Connected (LAN Ready)"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet Connected (LAN Ready)"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> "VPN Tunnel Active"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "Mobile Data (Relay Mode)"
            hasNet -> "Online"
            else -> "Offline (No Network)"
        }
    }

    fun getSubnetBroadcastAddresses(): List<InetAddress> {
        val out = mutableListOf<InetAddress>()
        runCatching {
            val ifaces = NetworkInterface.getNetworkInterfaces() ?: return@runCatching
            while (ifaces.hasMoreElements()) {
                val iface = ifaces.nextElement()
                if (!iface.isUp || iface.isLoopback) continue
                for (ia in iface.interfaceAddresses) {
                    val bcast = ia.broadcast
                    if (bcast != null && bcast !in out) {
                        out.add(bcast)
                    }
                }
            }
        }
        runCatching {
            val global = InetAddress.getByName("255.255.255.255")
            if (global !in out) out.add(global)
        }
        return out
    }

    /**
     * Probe all candidate hosts concurrently and return the fastest host that responds cleanly to /api/v1/ping.
     */
    fun findFastestReachableHost(
        hosts: List<String>,
        httpsPort: Int,
        certSha256: String,
        spkiSha256: String = ""
    ): String? {
        val cleanHosts = hosts.map { it.trim() }.filter { it.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(it) }.distinct()
        if (cleanHosts.isEmpty()) return null
        if (cleanHosts.size == 1) return cleanHosts[0]

        val probeClient = PinnedTlsClient.build(certSha256, spkiSha256, connectTimeoutSec = 3)
        val pool = Executors.newFixedThreadPool(minOf(6, cleanHosts.size))
        return try {
            val tasks = cleanHosts.map { host ->
                Callable<String> {
                    val url = "https://${PinnedTlsClient.formatUrlHost(host)}:$httpsPort/api/v1/ping"
                    val req = Request.Builder().url(url).get().build()
                    probeClient.newCall(req).execute().use { resp ->
                        if (resp.isSuccessful) host else error("HTTP ${resp.code}")
                    }
                }
            }
            runCatching { pool.invokeAny(tasks, 4, TimeUnit.SECONDS) }.getOrNull()
        } finally {
            pool.shutdownNow()
        }
    }

    private fun sha256Hex(raw: String): String =
        MessageDigest.getInstance("SHA-256").digest(raw.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

    fun discoverLaptopsOnLan(
        expectedLaptopId: String = "",
        shortCode: String = "",
        timeoutMs: Long = 2000L
    ): List<DiscoveredLaptop> {
        val results = linkedMapOf<String, DiscoveredLaptop>()
        val wifiMgr = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val lock = runCatching {
            wifiMgr?.createMulticastLock("ApexDiscoveryLock")?.apply {
                setReferenceCounted(false)
                acquire()
            }
        }.getOrNull()

        try {
            val normCode = if (shortCode.isNotBlank()) QrPayloadParser.normalizeShortCode(shortCode) else ""
            val codeHash = if (normCode.isNotBlank()) sha256Hex(normCode) else ""

            runCatching {
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    sock.soTimeout = 450

                    val v2Payload = JSONObject().apply {
                        put("type", "APEX_DISCOVER_V2")
                        if (expectedLaptopId.isNotBlank()) put("laptop_id", expectedLaptopId)
                        if (codeHash.isNotBlank()) put("short_code_hash", codeHash)
                    }.toString().toByteArray(Charsets.UTF_8)
                    val v1Payload = "APEX_DISCOVER_V1".toByteArray(Charsets.UTF_8)

                    val bcasts = getSubnetBroadcastAddresses()
                    for (addr in bcasts) {
                        runCatching { sock.send(DatagramPacket(v2Payload, v2Payload.size, addr, 8767)) }
                        if (expectedLaptopId.isBlank() && codeHash.isBlank()) {
                            runCatching { sock.send(DatagramPacket(v1Payload, v1Payload.size, addr, 8767)) }
                        }
                    }

                    val deadline = System.currentTimeMillis() + timeoutMs
                    val buf = ByteArray(4096)
                    while (System.currentTimeMillis() < deadline) {
                        val resp = DatagramPacket(buf, buf.size)
                        try {
                            sock.receive(resp)
                        } catch (_: SocketTimeoutException) {
                            continue
                        }
                        val obj = runCatching { JSONObject(String(resp.data, 0, resp.length, Charsets.UTF_8)) }.getOrNull() ?: continue
                        if (obj.optString("app") != "APEX_REMOTE") continue
                        val lid = obj.optString("laptop_id", "").trim()
                        if (lid.isBlank()) continue
                        if (expectedLaptopId.isNotBlank() && lid != expectedLaptopId) continue

                        val primary = obj.optString("host", "").trim()
                        val hostsList = mutableListOf<String>()
                        if (primary.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(primary)) hostsList.add(primary)
                        val arr = obj.optJSONArray("hosts")
                        if (arr != null) {
                            for (i in 0 until arr.length()) {
                                val h = arr.optString(i).trim()
                                if (h.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(h) && h !in hostsList) {
                                    hostsList.add(h)
                                }
                            }
                        }
                        val senderIp = resp.address?.hostAddress?.trim().orEmpty()
                        if (senderIp.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(senderIp) && senderIp !in hostsList) {
                            hostsList.add(0, senderIp)
                        }
                        if (hostsList.isEmpty()) continue

                        val item = DiscoveredLaptop(
                            host = hostsList.first(),
                            hosts = hostsList,
                            httpsPort = obj.optInt("https_port", 8765),
                            wssPort = obj.optInt("wss_port", 8766),
                            laptopId = lid,
                            laptopName = obj.optString("laptop_name", "APEX Laptop"),
                            certSha256 = obj.optString("cert_sha256", ""),
                            spkiSha256 = obj.optString("spki_sha256", ""),
                            e2eePub = obj.optString("e2ee_pub", ""),
                            relayUrl = obj.optString("relay_url", "")
                        )
                        results[lid] = item
                        if (expectedLaptopId.isNotBlank() || codeHash.isNotBlank()) break
                    }
                }
            }

            if (results.isEmpty()) {
                discoverViaMdns(expectedLaptopId)?.let { results[it.laptopId] = it }
            }
        } finally {
            runCatching { lock?.release() }
        }
        return results.values.toList()
    }

    @Suppress("DEPRECATION")
    private fun discoverViaMdns(expectedLaptopId: String = ""): DiscoveredLaptop? {
        val nsd = context.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return null
        val latch = CountDownLatch(1)
        var resolvedItem: DiscoveredLaptop? = null

        val discoveryListener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) = Unit
            override fun onServiceFound(service: NsdServiceInfo) {
                if (!service.serviceType.contains("_apex-remote")) return
                nsd.resolveService(service, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) = Unit
                    override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                        val hostAddr = serviceInfo.host?.hostAddress?.trim().orEmpty()
                        if (hostAddr.isBlank() || QrPayloadParser.isLoopbackOrUnspecified(hostAddr)) return
                        val httpsPort = serviceInfo.port.takeIf { it > 0 } ?: 8765
                        runCatching {
                            val identity = PinnedTlsClient.probeLeafIdentity(hostAddr, httpsPort)
                            val client = PinnedTlsClient.build(identity.certSha256, identity.spkiSha256, connectTimeoutSec = 3)
                            val req = Request.Builder().url("https://${PinnedTlsClient.formatUrlHost(hostAddr)}:$httpsPort/api/v1/pair/info").get().build()
                            client.newCall(req).execute().use { resp ->
                                val obj = JSONObject(resp.body?.string() ?: "{}")
                                if (obj.optString("app") != "APEX_REMOTE") return@use
                                val lid = obj.optString("laptop_id", "")
                                if (expectedLaptopId.isNotBlank() && lid != expectedLaptopId) return@use
                                val hostsList = mutableListOf(hostAddr)
                                val arr = obj.optJSONArray("hosts")
                                if (arr != null) {
                                    for (i in 0 until arr.length()) {
                                        val h = arr.optString(i).trim()
                                        if (h.isNotBlank() && !QrPayloadParser.isLoopbackOrUnspecified(h) && h !in hostsList) hostsList.add(h)
                                    }
                                }
                                resolvedItem = DiscoveredLaptop(
                                    host = hostAddr,
                                    hosts = hostsList,
                                    httpsPort = obj.optInt("https_port", httpsPort),
                                    wssPort = obj.optInt("wss_port", 8766),
                                    laptopId = lid,
                                    laptopName = obj.optString("laptop_name", "APEX Laptop"),
                                    certSha256 = identity.certSha256,
                                    spkiSha256 = identity.spkiSha256,
                                    e2eePub = obj.optString("e2ee_pub", ""),
                                    relayUrl = obj.optString("relay_url", "")
                                )
                                latch.countDown()
                            }
                        }
                    }
                })
            }

            override fun onServiceLost(service: NsdServiceInfo) = Unit
            override fun onDiscoveryStopped(serviceType: String) = Unit
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) { latch.countDown() }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
        }

        runCatching {
            nsd.discoverServices("_apex-remote._tcp.", NsdManager.PROTOCOL_DNS_SD, discoveryListener)
            latch.await(2200, TimeUnit.MILLISECONDS)
        }
        runCatching { nsd.stopServiceDiscovery(discoveryListener) }
        return resolvedItem
    }
}
