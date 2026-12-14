package com.linuxsujith.apexremote.network

import okhttp3.OkHttpClient
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.TimeUnit
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager

data class ProbedTlsIdentity(
    val certSha256: String,
    val spkiSha256: String
)

object PinnedTlsClient {
    fun formatUrlHost(host: String): String {
        val clean = host.trim()
        return if (clean.contains(":") && !clean.startsWith("[")) "[$clean]" else clean
    }

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun verifyPin(leaf: X509Certificate, expectedCertSha256Hex: String, expectedSpkiSha256Hex: String): Boolean {
        val normSpki = expectedSpkiSha256Hex.trim().lowercase()
        if (normSpki.isNotBlank()) {
            val actualSpki = sha256Hex(leaf.publicKey.encoded)
            if (actualSpki == normSpki) return true
        }
        val normCert = expectedCertSha256Hex.trim().lowercase()
        if (normCert.isNotBlank()) {
            val actualCert = sha256Hex(leaf.encoded)
            if (actualCert == normCert) return true
        }
        return false
    }

    fun build(
        expectedCertSha256Hex: String,
        expectedSpkiSha256Hex: String = "",
        connectTimeoutSec: Long = 8
    ): OkHttpClient {
        val trustManager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) = Unit

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                if (chain.isNullOrEmpty()) {
                    throw CertificateException("Empty server certificate chain")
                }
                val leaf = chain[0]
                if (!verifyPin(leaf, expectedCertSha256Hex, expectedSpkiSha256Hex)) {
                    throw CertificateException("TLS certificate/key pin mismatch! Possible MITM or wrong laptop.")
                }
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }

        val sslContext = SSLContext.getInstance("TLS")
        sslContext.init(null, arrayOf<TrustManager>(trustManager), SecureRandom())

        val verifier = HostnameVerifier { _, session ->
            val certs = runCatching { session.peerCertificates }.getOrNull() ?: return@HostnameVerifier false
            val leaf = certs.firstOrNull() as? X509Certificate ?: return@HostnameVerifier false
            verifyPin(leaf, expectedCertSha256Hex, expectedSpkiSha256Hex)
        }

        return OkHttpClient.Builder()
            .sslSocketFactory(sslContext.socketFactory, trustManager)
            .hostnameVerifier(verifier)
            .connectTimeout(connectTimeoutSec, TimeUnit.SECONDS)
            .readTimeout(60, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .pingInterval(20, TimeUnit.SECONDS)
            .build()
    }

    fun probeLeafIdentity(host: String, port: Int): ProbedTlsIdentity {
        var capturedCert = ""
        var capturedSpki = ""
        val probeTm = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) = Unit
            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                val leaf = chain?.firstOrNull() ?: throw CertificateException("Missing peer certificate")
                capturedCert = sha256Hex(leaf.encoded)
                capturedSpki = sha256Hex(leaf.publicKey.encoded)
            }
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }
        val sslContext = SSLContext.getInstance("TLS").apply {
            init(null, arrayOf<TrustManager>(probeTm), SecureRandom())
        }
        val probeClient = OkHttpClient.Builder()
            .sslSocketFactory(sslContext.socketFactory, probeTm)
            .hostnameVerifier { _, _ -> true }
            .connectTimeout(5, TimeUnit.SECONDS)
            .readTimeout(7, TimeUnit.SECONDS)
            .build()
        val req = okhttp3.Request.Builder()
            .url("https://${formatUrlHost(host)}:$port/api/v1/pair/info")
            .get()
            .build()
        probeClient.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("Laptop probe returned HTTP ${resp.code}")
            }
        }
        if (capturedCert.isBlank()) {
            throw IllegalStateException("Could not read TLS certificate fingerprint from $host:$port")
        }
        return ProbedTlsIdentity(certSha256 = capturedCert, spkiSha256 = capturedSpki)
    }

    fun probeLeafCertSha256(host: String, port: Int): String = probeLeafIdentity(host, port).certSha256
}
