package com.example.easymonitor

import org.junit.Assert.assertEquals
import org.junit.Test

class SignalProcConfigTest {
    @Test
    fun offlineWindowsUseFixedSampleCountsAndHalfWindowHops() {
        val windows = listOf(128, 256, 512, 1024, 2048)
        val hops = listOf(64, 128, 256, 512, 1024)
        assertEquals(windows, SignalProcConfig.SUPPORTED_OFFLINE_WINDOW_SIZES)
        assertEquals(hops, SignalProcConfig.SUPPORTED_OFFLINE_HOP_SIZES)

        val online = SignalProcConfig(customHopSize = 64)
        for ((window, hop) in windows.zip(hops)) {
            for (sampleRate in listOf(8000, 44100, 48000)) {
                val offline = online.copy(
                    executionMode = ExecutionMode.OFFLINE_POST_RECORDING,
                    sampleRate = sampleRate,
                    offlineWindowSize = window
                )
                assertEquals(window, offline.frameSize)
                assertEquals(hop, offline.hopSize)
                assertEquals(50, offline.overlapPercentage)
            }
        }
    }

    @Test
    fun onlineWindowsUseSecondsAndIgnoreOfflineHopOverrides() {
        val online = SignalProcConfig(offlineWindowSize = 128, offlineCustomHopSize = 64)
        assertEquals(500, online.windowDurationMs)
        assertEquals(listOf(500, 1000, 1500, 2000), SignalProcConfig.SUPPORTED_WINDOW_DURATIONS_MS)
        assertEquals(22050, online.frameSize)
        assertEquals(11025, online.hopSize)
    }
}
