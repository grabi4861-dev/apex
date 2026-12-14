package com.linuxsujith.apexremote

import com.linuxsujith.apexremote.network.ConnectionDiagnostics
import com.linuxsujith.apexremote.network.EndToEndCrypto
import com.linuxsujith.apexremote.network.PinnedTlsClient
import com.linuxsujith.apexremote.network.QrPayloadParser
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ConnectException
import java.net.SocketTimeoutException
import javax.net.ssl.SSLException

class UniversalPairingUnitTest {

    @Test
    fun e2eeCryptoRoundtripAndTamperDetection() {
        val (laptopPriv, laptopPub) = EndToEndCrypto.generateKeyPairBase64()
        val (phonePriv, phonePub) = EndToEndCrypto.generateKeyPairBase64()

        val payload = JSONObject()
            .put("type", "command")
            .put("text", "check system health")
            .put("auth_token", "secret-session-token")

        val env = EndToEndCrypto.encryptJson(
            payload,
            privateKeyB64 = phonePriv,
            publicKeyB64 = phonePub,
            peerPublicB64 = laptopPub,
            aad = "apex-1:rpc-1"
        )
        assertEquals("ECDH-P256-HKDF-AES256GCM", env.getString("alg"))
        assertFalse(env.getString("ct").contains("secret-session-token"))

        val decrypted = EndToEndCrypto.decryptJson(
            env,
            privateKeyB64 = laptopPriv,
            expectedPeerPubB64 = phonePub
        )
        assertEquals("check system health", decrypted.getString("text"))
        assertEquals("secret-session-token", decrypted.getString("auth_token"))

        // Tampered peer expectation must fail
        val (_, attackerPub) = EndToEndCrypto.generateKeyPairBase64()
        var mismatchCaught = false
        try {
            EndToEndCrypto.decryptJson(env, privateKeyB64 = laptopPriv, expectedPeerPubB64 = attackerPub)
        } catch (_: IllegalArgumentException) {
            mismatchCaught = true
        }
        assertTrue(mismatchCaught)
    }

    @Test
    fun qrPayloadParserValidatesHostsExpiryAndTokens() {
        val valid = JSONObject()
            .put("v", 2)
            .put("app", "APEX_REMOTE")
            .put("host", "10.20.30.40")
            .put("hosts", JSONArray(listOf("127.0.0.1", "10.20.30.40", "172.16.5.9")))
            .put("ipv6_hosts", JSONArray(listOf("fd00:1234::5")))
            .put("https_port", 8765)
            .put("wss_port", 8766)
            .put("laptop_id", "apex-abc123")
            .put("laptop_name", "Workstation")
            .put("cert_sha256", "deadbeef")
            .put("spki_sha256", "cafebabe")
            .put("e2ee_pub", "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE")
            .put("pair_token", "tok_123456")
            .put("short_code", "APX-654321")
            .put("relay_url", "wss://relay.example.com")
            .toString()

        val parsed = QrPayloadParser.parseQrJson(valid)
        assertEquals("10.20.30.40", parsed.host)
        assertFalse(parsed.hosts.contains("127.0.0.1"))
        assertTrue(parsed.hosts.contains("fd00:1234::5"))
        assertEquals("cafebabe", parsed.spkiSha256)
        assertEquals("wss://relay.example.com", parsed.relayUrl)

        // Short code normalization
        assertEquals("APX-123456", QrPayloadParser.normalizeShortCode("123456"))
        assertEquals("APX-123456", QrPayloadParser.normalizeShortCode(" apx-123456 "))

        // Expired QR rejected immediately
        val expiredJson = JSONObject(valid)
            .put("expires_at", "2020-01-01T00:00:00Z")
            .toString()
        var expiredCaught = false
        try {
            QrPayloadParser.parseQrJson(expiredJson, nowEpochMs = 1_760_000_000_000L)
        } catch (e: IllegalStateException) {
            expiredCaught = e.message?.contains("expired", ignoreCase = true) == true
        }
        assertTrue(expiredCaught)

        // Localhost-only QR without relay rejected
        val localOnly = JSONObject(valid)
            .put("host", "127.0.0.1")
            .put("hosts", JSONArray(listOf("127.0.0.1", "localhost")))
            .put("ipv6_hosts", JSONArray())
            .put("relay_url", "")
            .toString()
        var localCaught = false
        try {
            QrPayloadParser.parseQrJson(localOnly)
        } catch (_: IllegalStateException) {
            localCaught = true
        }
        assertTrue(localCaught)
    }

    @Test
    fun diagnosticsClassifiesFailuresAndFormatsIpv6Urls() {
        assertEquals("[fd00::1]", PinnedTlsClient.formatUrlHost("fd00::1"))
        assertEquals("192.168.1.10", PinnedTlsClient.formatUrlHost("192.168.1.10"))

        val offline = ConnectionDiagnostics.classifyThrowable(RuntimeException("any"), hasNetwork = false)
        assertEquals(ConnectionDiagnostics.INTERNET_UNAVAILABLE, offline.code)

        val timeout = ConnectionDiagnostics.classifyThrowable(SocketTimeoutException("connect timed out"))
        assertEquals(ConnectionDiagnostics.FIREWALL_BLOCKING, timeout.code)

        val refused = ConnectionDiagnostics.classifyThrowable(ConnectException("ECONNREFUSED"))
        assertEquals(ConnectionDiagnostics.LAPTOP_SERVICE_UNAVAILABLE, refused.code)

        val tlsErr = ConnectionDiagnostics.classifyThrowable(SSLException("pin mismatch"))
        assertEquals(ConnectionDiagnostics.AUTHENTICATION_FAILURE, tlsErr.code)

        val expired = ConnectionDiagnostics.classifyThrowable(IllegalStateException("Pairing session expired"))
        assertEquals(ConnectionDiagnostics.EXPIRED_PAIRING_SESSION, expired.code)
    }
}
