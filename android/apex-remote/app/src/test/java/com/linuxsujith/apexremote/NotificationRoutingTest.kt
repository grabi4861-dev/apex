package com.linuxsujith.apexremote

import com.linuxsujith.apexremote.notifications.NotificationHelper
import org.junit.Assert.assertEquals
import org.junit.Test

class NotificationRoutingTest {
    @Test
    fun alertCategoriesRouteToExpectedChannels() {
        assertEquals(
            NotificationHelper.CHANNEL_CRITICAL,
            NotificationHelper.channelForAlert("battery", "critical")
        )
        assertEquals(
            NotificationHelper.CHANNEL_BATTERY,
            NotificationHelper.channelForAlert("battery", "warning")
        )
        assertEquals(
            NotificationHelper.CHANNEL_TEMPERATURE,
            NotificationHelper.channelForAlert("temperature", "warning")
        )
        assertEquals(
            NotificationHelper.CHANNEL_STORAGE,
            NotificationHelper.channelForAlert("storage", "warning")
        )
        assertEquals(
            NotificationHelper.CHANNEL_PERFORMANCE,
            NotificationHelper.channelForAlert("memory", "warning")
        )
        assertEquals(
            NotificationHelper.CHANNEL_PERFORMANCE,
            NotificationHelper.channelForAlert("cpu", "warning")
        )
        assertEquals(
            NotificationHelper.CHANNEL_BREAK,
            NotificationHelper.channelForAlert("rest", "info")
        )
        assertEquals(
            NotificationHelper.CHANNEL_COMMANDS,
            NotificationHelper.channelForAlert("command", "info")
        )
    }
}
