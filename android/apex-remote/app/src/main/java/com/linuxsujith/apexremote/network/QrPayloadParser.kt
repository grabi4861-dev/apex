package com.linuxsujith.apexremote.network

import org.json.JSONObject
import java.time.Instant
import java.time.OffsetDateTime
import java.util.Locale

data class ParsedQrPayload(
    val host: String,
    val hosts: List<String>,
    val ipv6Hosts: List<String>,
    val httpsPort: Int,
    val wssPort: Int,
    val laptopId: String,
    val laptopName: String,
    val certSha256: String,
    val spkiSha256: String,
    val e2eePub: String,
    val pairToken: String,
    val shortCode: String,
    val relayUrl: String,
    val expiresAt: String
)

object QrPayloadParser {
    fun isLoopbackOrUnspecified(host: String): Boolean {
        val h = host.trim().lowercase(Locale.US)
        return h == "localhost" || h == "127.0.0.1" || h == "::1" || h == "0.0.0.0" || h == "::"
    }

    fun normalizeShortCode(raw: String): String {
        val clean = raw.trim().uppercase(Locale.US)
        return if (clean.length == 6 && clean.all { it.isDigit() }) "APX-$clean" else clean
    }

    fun isIsoTimestampExpired(expiresAt: String, nowEpochMs: Long = System.currentTimeMillis()): Boolean {
        val clean = expiresAt.trim()
        if (clean.isBlank()) return false
        return runCatching {
            val expMs = runCatching { OffsetDateTime.parse(clean).toInstant().toEpochMilli() }
                .getOrElse { Instant.parse(clean).toEpochMilli() }
            nowEpochMs > expMs + 5_000L // small 5s clock-skew grace; server enforces monotonic TTL authoritatively
        }.getOrDefault(false)
    }

    fun parseQrJson(qrJson: String, nowEpochMs: Long = System.currentTimeMillis()): ParsedQrPayload {
        val qr = runCatching { JSONObject(qrJson.trim()) }.getOrElse {
            throw IllegalArgumentException("Invalid pairing token: QR code is not valid JSON.")
        }
        if (qr.optString("app") != "APEX_REMOTE") {
            throw IllegalArgumentException("Not an APEX Remote pairing QR code.")
        }

        val expiresAt = qr.optString("expires_at", "").trim()
        if (isIsoTimestampExpired(expiresAt, nowEpochMs)) {
            throw IllegalStateException("Pairing session expired. Generate a fresh QR code on your laptop.")
        }

        val host = qr.optString("host", "").trim()
        val hostsList = mutableListOf<String>()
        if (host.isNotBlank() && !isLoopbackOrUnspecified(host)) hostsList.add(host)
        val hostsArr = qr.optJSONArray("hosts")
        if (hostsArr != null) {
            for (i in 0 until hostsArr.length()) {
                val h = hostsArr.optString(i).trim()
                if (h.isNotBlank() && !isLoopbackOrUnspecified(h) && h !in hostsList) {
                    hostsList.add(h)
                }
            }
        }
        val ipv6Hosts = mutableListOf<String>()
        val ipv6Arr = qr.optJSONArray("ipv6_hosts")
        if (ipv6Arr != null) {
            for (i in 0 until ipv6Arr.length()) {
                val h = ipv6Arr.optString(i).trim()
                if (h.isNotBlank() && !isLoopbackOrUnspecified(h) && h !in ipv6Hosts) {
                    ipv6Hosts.add(h)
                    if (h !in hostsList) hostsList.add(h)
                }
            }
        }

        val httpsPort = qr.optInt("https_port", 8765)
        val wssPort = qr.optInt("wss_port", 8766)
        val laptopId = qr.optString("laptop_id", "").trim()
        require(laptopId.isNotBlank()) { "Invalid pairing token: missing laptop_id." }
        val laptopName = qr.optString("laptop_name", "APEX Laptop").ifBlank { "APEX Laptop" }
        val certSha256 = qr.optString("cert_sha256", "").trim()
        val spkiSha256 = qr.optString("spki_sha256", "").trim()
        require(certSha256.isNotBlank() || spkiSha256.isNotBlank()) {
            "Invalid pairing token: missing TLS identity pin."
        }
        val e2eePub = qr.optString("e2ee_pub", "").trim()
        val pairToken = qr.optString("pair_token", "").trim()
        val shortCode = qr.optString("short_code", "").trim()
        val relayUrl = qr.optString("relay_url", "").trim()

        if (hostsList.isEmpty() && !relayUrl.startsWith("wss://")) {
            throw IllegalStateException(
                "QR code contains only localhost/virtual addresses and no relay URL. Connect your laptop to Wi-Fi and regenerate the QR."
            )
        }
        if (pairToken.isBlank() && shortCode.isBlank()) {
            throw IllegalArgumentException("Invalid pairing token: missing pair_token and short_code.")
        }

        return ParsedQrPayload(
            host = hostsList.firstOrNull() ?: "",
            hosts = hostsList,
            ipv6Hosts = ipv6Hosts,
            httpsPort = httpsPort,
            wssPort = wssPort,
            laptopId = laptopId,
            laptopName = laptopName,
            certSha256 = certSha256,
            spkiSha256 = spkiSha256,
            e2eePub = e2eePub,
            pairToken = pairToken,
            shortCode = shortCode,
            relayUrl = relayUrl,
            expiresAt = expiresAt
        )
    }
}
