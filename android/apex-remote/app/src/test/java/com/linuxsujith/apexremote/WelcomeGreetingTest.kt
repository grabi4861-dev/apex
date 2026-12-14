package com.linuxsujith.apexremote

import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalTime

class WelcomeGreetingTest {
    @Test
    fun timeGreetingMatchesLocalHours() {
        assertEquals("Good morning.", WelcomeActivity.computeTimeGreeting(LocalTime.of(7, 30)))
        assertEquals("Good afternoon.", WelcomeActivity.computeTimeGreeting(LocalTime.of(14, 15)))
        assertEquals("Good evening.", WelcomeActivity.computeTimeGreeting(LocalTime.of(18, 45)))
        assertEquals("Good night.", WelcomeActivity.computeTimeGreeting(LocalTime.of(23, 10)))
        assertEquals("Good night.", WelcomeActivity.computeTimeGreeting(LocalTime.of(2, 0)))
    }
}
