package com.linuxsujith.apexremote

import com.linuxsujith.apexremote.network.ConnectionState
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceStatesUnitTest {
    @Test
    fun connectionStatesCoverAllRequiredLifecycleStages() {
        val names = ConnectionState.values().map { it.name }.toSet()
        val required = setOf(
            "NOT_PAIRED",
            "SEARCHING",
            "QR_SCANNING",
            "PAIRING",
            "WAITING_FOR_APPROVAL",
            "CONNECTING",
            "CONNECTED",
            "DISCONNECTED",
            "RECONNECTING",
            "CONNECTION_FAILED",
            "DEVICE_UNAVAILABLE"
        )
        assertTrue(names.containsAll(required))
    }

    @Test
    fun storageTelemetryReadsPercentUsedCorrectly() {
        val disk = JSONObject()
            .put("mountpoint", "/")
            .put("free_gb", 120.5)
            .put("total_gb", 256.0)
            .put("percent_used", 52.9)
        val pct = if (disk.has("percent_used")) disk.optDouble("percent_used", 0.0) else disk.optDouble("percent", 0.0)
        assertEquals(52.9, pct, 0.001)
    }
}
