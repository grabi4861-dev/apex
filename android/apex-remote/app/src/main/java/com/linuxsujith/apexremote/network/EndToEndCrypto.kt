package com.linuxsujith.apexremote.network

import org.json.JSONObject
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.PublicKey
import java.security.SecureRandom
import java.security.spec.ECGenParameterSpec
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * End-to-End Encryption (ECDH P-256 + HKDF-SHA256 + AES-256-GCM) matching Python remote/crypto.py.
 */
object EndToEndCrypto {
    private const val ALG = "ECDH-P256-HKDF-AES256GCM"
    private val HKDF_SALT = "APEX_E2EE_V1".toByteArray(Charsets.UTF_8)
    private val random = SecureRandom()

    fun generateKeyPairBase64(): Pair<String, String> {
        val gen = KeyPairGenerator.getInstance("EC")
        gen.initialize(ECGenParameterSpec("secp256r1"), random)
        val kp = gen.generateKeyPair()
        val privB64 = Base64.getEncoder().encodeToString(kp.private.encoded)
        val pubB64 = Base64.getEncoder().encodeToString(kp.public.encoded)
        return privB64 to pubB64
    }

    fun decodePrivateKey(privB64: String): PrivateKey {
        val bytes = Base64.getDecoder().decode(privB64.trim())
        return KeyFactory.getInstance("EC").generatePrivate(PKCS8EncodedKeySpec(bytes))
    }

    fun decodePublicKey(pubB64: String): PublicKey {
        val bytes = Base64.getDecoder().decode(pubB64.trim())
        return KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(bytes))
    }

    fun deriveSharedAesKey(
        privateKey: PrivateKey,
        peerPublicKey: PublicKey,
        context: String = "apex-remote-e2ee"
    ): ByteArray {
        val ka = KeyAgreement.getInstance("ECDH")
        ka.init(privateKey)
        ka.doPhase(peerPublicKey, true)
        val sharedSecret = ka.generateSecret()

        // RFC 5869 HKDF-SHA256 (32-byte output)
        val extractMac = Mac.getInstance("HmacSHA256")
        extractMac.init(SecretKeySpec(HKDF_SALT, "HmacSHA256"))
        val prk = extractMac.doFinal(sharedSecret)

        val expandMac = Mac.getInstance("HmacSHA256")
        expandMac.init(SecretKeySpec(prk, "HmacSHA256"))
        expandMac.update(context.toByteArray(Charsets.UTF_8))
        expandMac.update(byteArrayOf(0x01))
        return expandMac.doFinal().copyOf(32)
    }

    fun encryptJson(
        payload: JSONObject,
        privateKeyB64: String,
        publicKeyB64: String,
        peerPublicB64: String,
        context: String = "apex-remote-e2ee",
        aad: String = ""
    ): JSONObject {
        val priv = decodePrivateKey(privateKeyB64)
        val peerPub = decodePublicKey(peerPublicB64)
        val aesKey = deriveSharedAesKey(priv, peerPub, context)
        val iv = ByteArray(12).also { random.nextBytes(it) }

        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(aesKey, "AES"), GCMParameterSpec(128, iv))
        if (aad.isNotEmpty()) {
            cipher.updateAAD(aad.toByteArray(Charsets.UTF_8))
        }
        val ct = cipher.doFinal(payload.toString().toByteArray(Charsets.UTF_8))
        return JSONObject()
            .put("v", 1)
            .put("alg", ALG)
            .put("sender_pub", publicKeyB64)
            .put("iv", Base64.getEncoder().encodeToString(iv))
            .put("ct", Base64.getEncoder().encodeToString(ct))
            .put("aad", aad)
            .put("ctx", context)
    }

    fun decryptJson(
        envelope: JSONObject,
        privateKeyB64: String,
        expectedPeerPubB64: String? = null
    ): JSONObject {
        val alg = envelope.optString("alg", "")
        require(alg == ALG) { "Unsupported E2EE algorithm: $alg" }
        val senderPubB64 = envelope.optString("sender_pub", "").trim()
        require(senderPubB64.isNotBlank()) { "Missing sender_pub in E2EE envelope" }
        if (!expectedPeerPubB64.isNullOrBlank()) {
            require(senderPubB64 == expectedPeerPubB64.trim()) { "E2EE peer public key mismatch" }
        }

        val priv = decodePrivateKey(privateKeyB64)
        val peerPub = decodePublicKey(senderPubB64)
        val ctx = envelope.optString("ctx", "apex-remote-e2ee")
        val aad = envelope.optString("aad", "")
        val iv = Base64.getDecoder().decode(envelope.getString("iv"))
        val ct = Base64.getDecoder().decode(envelope.getString("ct"))
        val aesKey = deriveSharedAesKey(priv, peerPub, ctx)

        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(aesKey, "AES"), GCMParameterSpec(128, iv))
        if (aad.isNotEmpty()) {
            cipher.updateAAD(aad.toByteArray(Charsets.UTF_8))
        }
        val pt = cipher.doFinal(ct)
        return JSONObject(String(pt, Charsets.UTF_8))
    }
}
