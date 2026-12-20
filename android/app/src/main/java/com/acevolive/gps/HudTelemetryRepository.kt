package com.acevolive.gps

import android.os.SystemClock
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.sse.EventSource
import okhttp3.sse.EventSourceListener
import okhttp3.sse.EventSources
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class HudUiState(
    val host: String = "192.168.68.88:47700",
    val connected: Boolean = false,
    val statusLabel: String = "DISCONNECTED",
    val speedKmh: Double = 0.0,
    val topKmh: Double = 0.0,
    val headingDeg: Double = 0.0,
    val altitudeM: Double = 0.0,
    val tripKm: Double = 0.0,
    val actualHz: Double = 0.0,
    val lastSeq: Long = -1L,
    val ageMs: Long = -1L,
    val useMph: Boolean = false,
    val landscapeLock: Boolean = true
)

class HudTelemetryRepository(private val scope: CoroutineScope) {
    private val client = OkHttpClient.Builder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .retryOnConnectionFailure(true)
        .build()

    private val _state = MutableStateFlow(HudUiState())
    val state: StateFlow<HudUiState> = _state

    private var eventSource: EventSource? = null
    private var lastPacketElapsedMs: Long = 0L
    private var ageJob: Job? = null

    fun setHost(host: String) {
        _state.value = _state.value.copy(host = host.trim())
    }

    fun toggleUnits() {
        _state.value = _state.value.copy(useMph = !_state.value.useMph)
    }

    fun toggleLandscapeLock() {
        _state.value = _state.value.copy(landscapeLock = !_state.value.landscapeLock)
    }

    fun connect() {
        disconnect(keepStatus = "CONNECTING")
        val url = "${normalizedBaseUrl()}/stream?hz=60"
        val request = Request.Builder().url(url).build()
        val factory = EventSources.createFactory(client)

        eventSource = factory.newEventSource(request, object : EventSourceListener() {
            override fun onOpen(eventSource: EventSource, response: Response) {
                _state.value = _state.value.copy(statusLabel = "STREAMING")
            }

            override fun onEvent(
                eventSource: EventSource,
                id: String?,
                type: String?,
                data: String
            ) {
                try {
                    val obj = JSONObject(data)
                    val seq = obj.optLong("seq", -1L)
                    if (seq != -1L && seq == _state.value.lastSeq) return
                    applyPoseJson(obj, seq)
                } catch (_: Exception) {
                }
            }

            override fun onFailure(
                eventSource: EventSource,
                t: Throwable?,
                response: Response?
            ) {
                _state.value = _state.value.copy(
                    connected = false,
                    statusLabel = "RECONNECTING"
                )
                scope.launch { fetchPoseOnce() }
            }

            override fun onClosed(eventSource: EventSource) {
                _state.value = _state.value.copy(
                    connected = false,
                    statusLabel = "DISCONNECTED"
                )
            }
        })

        ageJob?.cancel()
        ageJob = scope.launch {
            while (isActive) {
                delay(50L)
                if (lastPacketElapsedMs > 0L) {
                    val age = (SystemClock.elapsedRealtime() - lastPacketElapsedMs).coerceAtLeast(0L)
                    val cur = _state.value
                    val nextStatus = when {
                        !cur.connected && cur.statusLabel == "LIVE" -> "NO SHM"
                        age > 500L && cur.statusLabel == "LIVE" -> "STALE"
                        else -> cur.statusLabel
                    }
                    _state.value = cur.copy(ageMs = age, statusLabel = nextStatus)
                }
            }
        }
    }

    fun disconnect(keepStatus: String = "DISCONNECTED") {
        ageJob?.cancel()
        ageJob = null
        eventSource?.cancel()
        eventSource = null
        _state.value = _state.value.copy(connected = false, statusLabel = keepStatus)
    }

    suspend fun fetchPoseOnce(): Boolean = withContext(Dispatchers.IO) {
        try {
            val req = Request.Builder().url("${normalizedBaseUrl()}/pose").get().build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@withContext false
                val body = resp.body?.string() ?: return@withContext false
                val obj = JSONObject(body)
                applyPoseJson(obj, obj.optLong("seq", _state.value.lastSeq))
                true
            }
        } catch (_: Exception) {
            false
        }
    }

    suspend fun resetTrip(): Boolean = withContext(Dispatchers.IO) {
        postEndpoint("/reset_trip")
    }

    suspend fun resetFog(): Boolean = withContext(Dispatchers.IO) {
        postEndpoint("/reset_fog")
    }

    private fun applyPoseJson(obj: JSONObject, seq: Long) {
        lastPacketElapsedMs = SystemClock.elapsedRealtime()
        val cur = _state.value
        val connected = obj.optBoolean("connected", false)
        _state.value = cur.copy(
            connected = connected,
            statusLabel = if (connected) "LIVE" else "NO SHM",
            speedKmh = obj.optDouble("speed_kmh", 0.0),
            topKmh = obj.optDouble("top_kmh", cur.topKmh),
            headingDeg = obj.optDouble("heading", 0.0),
            altitudeM = obj.optDouble("alt", 0.0),
            tripKm = obj.optDouble("trip_km", 0.0),
            actualHz = obj.optDouble("actual_hz", 0.0),
            lastSeq = seq,
            ageMs = 0L
        )
    }

    private fun normalizedBaseUrl(): String {
        val clean = _state.value.host.trim().removePrefix("http://").removePrefix("https://")
        return "http://$clean"
    }

    private fun postEndpoint(path: String): Boolean {
        return try {
            val req = Request.Builder()
                .url("${normalizedBaseUrl()}$path")
                .post(ByteArray(0).toRequestBody(null))
                .build()
            client.newCall(req).execute().use { it.isSuccessful }
        } catch (_: Exception) {
            false
        }
    }
}