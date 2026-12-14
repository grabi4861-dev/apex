package com.linuxsujith.apexremote.network

import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException

data class DiagnosticReport(
    val code: String,
    val title: String,
    val explanation: String,
    val correctiveAction: String
) {
    fun formatSummary(): String = "$title: $explanation\nFix: $correctiveAction"
}

object ConnectionDiagnostics {
    const val LAPTOP_SERVICE_UNAVAILABLE = "LAPTOP_SERVICE_UNAVAILABLE"
    const val INCORRECT_NETWORK_ADDRESS = "INCORRECT_NETWORK_ADDRESS"
    const val FIREWALL_BLOCKING = "FIREWALL_BLOCKING"
    const val PORT_CONFLICT = "PORT_CONFLICT"
    const val INVALID_PAIRING_TOKEN = "INVALID_PAIRING_TOKEN"
    const val EXPIRED_PAIRING_SESSION = "EXPIRED_PAIRING_SESSION"
    const val AUTHENTICATION_FAILURE = "AUTHENTICATION_FAILURE"
    const val RELAY_UNAVAILABLE = "RELAY_UNAVAILABLE"
    const val INTERNET_UNAVAILABLE = "INTERNET_UNAVAILABLE"
    const val CAMERA_PERMISSION_DENIED = "CAMERA_PERMISSION_DENIED"
    const val UNSUPPORTED_NETWORK_CONFIG = "UNSUPPORTED_NETWORK_CONFIG"

    fun classifyThrowable(t: Throwable, hasNetwork: Boolean = true, hasRelay: Boolean = false): DiagnosticReport {
        val msg = t.message.orEmpty()
        val low = msg.lowercase()
        return when {
            !hasNetwork -> DiagnosticReport(
                code = INTERNET_UNAVAILABLE,
                title = "Phone Network Offline",
                explanation = "Android reports no active Wi-Fi or mobile data connection.",
                correctiveAction = "Connect your phone to Wi-Fi (same network as your laptop) or mobile data with Relay enabled."
            )
            low.contains("expired") -> DiagnosticReport(
                code = EXPIRED_PAIRING_SESSION,
                title = "Pairing Session Expired",
                explanation = msg.ifBlank { "The QR pairing session or approval countdown expired." },
                correctiveAction = "Click 'Generate QR' on your APEX laptop to start a fresh pairing session."
            )
            low.contains("invalid pairing") || low.contains("missing pairing token") || low.contains("not an apex") -> DiagnosticReport(
                code = INVALID_PAIRING_TOKEN,
                title = "Invalid Pairing Code or QR",
                explanation = msg.ifBlank { "The scanned QR payload or APX pairing code was invalid." },
                correctiveAction = "Scan the active QR code displayed in APEX Desktop -> Devices & Camera."
            )
            low.contains("pin mismatch") || low.contains("revoked") || low.contains("unauthorized") || low.contains("declined") -> DiagnosticReport(
                code = AUTHENTICATION_FAILURE,
                title = "Authentication Rejected",
                explanation = msg.ifBlank { "Device authentication failed, was declined, or was revoked." },
                correctiveAction = "Generate a new QR code on your laptop, scan it, and click 'Approve Device' on the laptop."
            )
            low.contains("localhost") || low.contains("127.0.0.1") || low.contains("virtual") -> DiagnosticReport(
                code = INCORRECT_NETWORK_ADDRESS,
                title = "Unreachable Laptop Address",
                explanation = msg.ifBlank { "The QR or manual host points to a loopback or virtual adapter address." },
                correctiveAction = "Connect your laptop to Wi-Fi or Ethernet and regenerate the QR code."
            )
            low.contains("relay") -> DiagnosticReport(
                code = RELAY_UNAVAILABLE,
                title = "Remote Relay Unreachable",
                explanation = msg.ifBlank { "Could not connect to the configured WSS relay server." },
                correctiveAction = "Verify APEX_RELAY_URL (wss://...) is running and reachable, or connect both devices to the same Wi-Fi."
            )
            t is UnknownHostException -> DiagnosticReport(
                code = INTERNET_UNAVAILABLE,
                title = "DNS Resolution Failed",
                explanation = "Could not resolve target host: $msg",
                correctiveAction = "Check your internet or Wi-Fi connection and verify the relay/host address."
            )
            t is SocketTimeoutException || low.contains("timed out") || low.contains("timeout") -> DiagnosticReport(
                code = FIREWALL_BLOCKING,
                title = "Connection Timed Out (Firewall or Network Isolation)",
                explanation = "Phone reached out to the laptop LAN endpoint but received no response ($msg).",
                correctiveAction = if (hasRelay) {
                    "Allow APEX ports in your laptop firewall or switch to WSS Relay for cross-network pairing."
                } else {
                    "Ensure phone & laptop are on the same Wi-Fi (not Guest/AP-isolated) and allow APEX ports in your laptop firewall."
                }
            )
            t is ConnectException || low.contains("econnrefused") || low.contains("connection refused") -> DiagnosticReport(
                code = LAPTOP_SERVICE_UNAVAILABLE,
                title = "Laptop Service Not Listening on Port",
                explanation = "The laptop refused the connection ($msg). APEX Remote may be stopped or bound to a different port.",
                correctiveAction = "Open APEX Desktop -> Devices & Camera, verify Server: Running, and generate a fresh QR code."
            )
            t is SSLException -> DiagnosticReport(
                code = AUTHENTICATION_FAILURE,
                title = "TLS Security Handshake Failed",
                explanation = msg.ifBlank { "Secure TLS verification failed." },
                correctiveAction = "Regenerate a fresh QR code on the laptop and re-pair if the laptop identity changed."
            )
            low.contains("auto-discover") || low.contains("different network") -> DiagnosticReport(
                code = UNSUPPORTED_NETWORK_CONFIG,
                title = "LAN Discovery Blocked or Different Network",
                explanation = msg,
                correctiveAction = "Scan the QR code directly, enter Laptop IP + Port manually, or configure a WSS Relay for off-LAN access."
            )
            else -> DiagnosticReport(
                code = LAPTOP_SERVICE_UNAVAILABLE,
                title = "Connection Failed",
                explanation = msg.ifBlank { t.javaClass.simpleName },
                correctiveAction = "Verify APEX Desktop is running on your laptop and check Connection Diagnostics."
            )
        }
    }
}
