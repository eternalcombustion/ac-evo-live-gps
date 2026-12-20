package com.acevolive.gps

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.location.Criteria
import android.location.Location
import android.location.LocationManager
import android.location.provider.ProviderProperties
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread
import kotlin.math.cos
import kotlin.math.sin

class MockService : Service() {

    companion object {
        const val EXTRA_HOST = "host"
        @Volatile var isRunning = false
        @Volatile var statusText = "STOPPED"
        @Volatile var isLive = false
        var onUpdate: ((Boolean, String) -> Unit)? = null
        private val ui = Handler(Looper.getMainLooper())

        fun emit(live: Boolean, msg: String) {
            isLive = live
            statusText = msg
            ui.post { onUpdate?.invoke(live, msg) }
        }
    }

    private lateinit var lm: LocationManager
    private val providers = buildList {
        add(LocationManager.GPS_PROVIDER)
        add(LocationManager.NETWORK_PROVIDER)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            add(LocationManager.FUSED_PROVIDER)
        }
    }
    private val activeProviders = CopyOnWriteArrayList<String>()
    private val stateLock = Any()
    private val channelId = "acevo_gps_fg"

    private var lat = 0.0
    private var lon = 0.0
    private var alt = 0.0
    private var speedMps = 0.0
    private var headingDeg = 0.0
    private var lastFixMs = 0L
    private var hasFix = false
    private var connected = false

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (isRunning) return START_STICKY

        val rawHost = intent?.getStringExtra(EXTRA_HOST)?.trim().orEmpty()
        val baseUrl = if (rawHost.startsWith("http://") || rawHost.startsWith("https://")) {
            rawHost.trimEnd('/')
        } else {
            "http://${rawHost.trimEnd('/')}"
        }

        try {
            val notif = buildNotif("Connecting to $baseUrl")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(101, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
            } else {
                startForeground(101, notif)
            }
        } catch (_: SecurityException) {
            emit(false, "ERROR: Grant Location permission first")
            stopSelf()
            return START_NOT_STICKY
        }

        lm = getSystemService(LOCATION_SERVICE) as LocationManager

        val powerUsage = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            ProviderProperties.POWER_USAGE_LOW
        } else {
            @Suppress("DEPRECATION") Criteria.POWER_LOW
        }
        val accuracyLevel = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            ProviderProperties.ACCURACY_FINE
        } else {
            @Suppress("DEPRECATION") Criteria.ACCURACY_FINE
        }

        activeProviders.clear()
        for (p in providers) {
            try {
                try { lm.removeTestProvider(p) } catch (_: Exception) {}
                lm.addTestProvider(
                    p, false, false, false, false,
                    true, true, true,
                    powerUsage,
                    accuracyLevel
                )
                lm.setTestProviderEnabled(p, true)
                activeProviders.add(p)
            } catch (_: SecurityException) {
                if (activeProviders.isEmpty()) {
                    emit(false, "ERROR: Select this app in Developer options -> Select mock location app")
                    stopSelf()
                    return START_NOT_STICKY
                }
            } catch (_: IllegalArgumentException) {
                // Provider unavailable on this device
            }
        }

        synchronized(stateLock) {
            hasFix = false
            connected = false
        }

        isRunning = true
        emit(false, "Connecting to $baseUrl ...")

        // Thread 1: HTTP poll at 4 Hz
        thread(isDaemon = true) {
            while (isRunning) {
                var conn: HttpURLConnection? = null
                try {
                    conn = (URL("$baseUrl/").openConnection() as HttpURLConnection).apply {
                        connectTimeout = 1000
                        readTimeout = 1000
                    }
                    if (conn.responseCode == 200) {
                        val body = conn.inputStream.bufferedReader().use { it.readText() }
                        val j = JSONObject(body)
                        val isConnected = j.optBoolean("connected", false)

                        if (!isConnected) {
                            synchronized(stateLock) {
                                connected = false
                                hasFix = false
                            }
                            emit(false, "PC connected - waiting for AC EVO session...")
                        } else {
                            val nextLat = j.optDouble("lat", Double.NaN)
                            val nextLon = j.optDouble("lon", Double.NaN)
                            val nextAlt = j.optDouble("alt", 0.0)
                            val nextSpeed = j.optDouble("speed_mps", 0.0)
                            val nextHeading = j.optDouble("heading", 0.0)

                            val validCoords =
                                nextLat.isFinite() && nextLon.isFinite() &&
                                        nextLat in -90.0..90.0 && nextLon in -180.0..180.0

                            if (validCoords) {
                                val safeAlt = if (nextAlt.isFinite()) nextAlt else 0.0
                                val safeSpeed = if (nextSpeed.isFinite() && nextSpeed >= 0.0) nextSpeed else 0.0
                                val safeHeading = if (nextHeading.isFinite()) nextHeading else 0.0
                                val nowElapsed = SystemClock.elapsedRealtime()

                                synchronized(stateLock) {
                                    connected = true
                                    lat = nextLat
                                    lon = nextLon
                                    alt = safeAlt
                                    speedMps = safeSpeed
                                    headingDeg = safeHeading
                                    lastFixMs = nowElapsed
                                    hasFix = true
                                }

                                val kmh = safeSpeed * 3.6
                                emit(true, "LIVE | %.5f, %.5f | %.0f km/h | %.0f°".format(nextLat, nextLon, kmh, safeHeading))
                            } else {
                                synchronized(stateLock) {
                                    hasFix = false
                                }
                                emit(false, "ERROR: Invalid lat/lon from PC")
                            }
                        }
                    } else {
                        emit(false, "ERROR: HTTP ${conn.responseCode} from PC")
                    }
                } catch (_: Exception) {
                    emit(false, "ERROR: PC unreachable ($baseUrl)")
                } finally {
                    conn?.disconnect()
                }
                Thread.sleep(250)
            }
        }

        // Thread 2: 5 Hz smooth dead-reckoning injector
        thread(isDaemon = true) {
            while (isRunning) {
                val snapshot = synchronized(stateLock) {
                    if (!hasFix || !connected) {
                        null
                    } else {
                        FixSnapshot(lat, lon, alt, speedMps, headingDeg, lastFixMs)
                    }
                }

                if (snapshot != null) {
                    val dtSec = ((SystemClock.elapsedRealtime() - snapshot.lastFixMs) / 1000.0).coerceIn(0.0, 0.75)
                    val hRad = Math.toRadians(snapshot.headingDeg)
                    val outLat = snapshot.lat + (snapshot.speedMps * dtSec * cos(hRad)) / 111132.0
                    val cosLat = cos(Math.toRadians(snapshot.lat)).coerceAtLeast(0.01)
                    val outLon = snapshot.lon + (snapshot.speedMps * dtSec * sin(hRad)) / (111132.0 * cosLat)

                    val validOut =
                        outLat.isFinite() && outLon.isFinite() &&
                                outLat in -90.0..90.0 && outLon in -180.0..180.0

                    if (validOut) {
                        val safeAlt = if (snapshot.alt.isFinite()) snapshot.alt else 0.0
                        val safeSpeed = if (snapshot.speedMps.isFinite() && snapshot.speedMps >= 0.0) snapshot.speedMps.toFloat() else 0f
                        val safeBearing = if (snapshot.headingDeg.isFinite()) snapshot.headingDeg.toFloat() else 0f
                        val nowMs = System.currentTimeMillis()
                        val nowNs = SystemClock.elapsedRealtimeNanos()

                        for (p in activeProviders) {
                            try {
                                val loc = Location(p).apply {
                                    latitude = outLat
                                    longitude = outLon
                                    altitude = safeAlt
                                    speed = safeSpeed
                                    bearing = safeBearing
                                    accuracy = 1.5f
                                    verticalAccuracyMeters = 2.0f
                                    speedAccuracyMetersPerSecond = 0.5f
                                    bearingAccuracyDegrees = 2.0f
                                    time = nowMs
                                    elapsedRealtimeNanos = nowNs
                                }
                                lm.setTestProviderLocation(p, loc)
                            } catch (_: SecurityException) {
                                emit(false, "ERROR: Mock permission revoked")
                                stopSelf()
                                break
                            } catch (_: IllegalArgumentException) {
                                // Skip malformed provider frame instead of crashing process
                            }
                        }
                    }
                }
                Thread.sleep(200)
            }
        }

        return START_STICKY
    }

    private data class FixSnapshot(
        val lat: Double,
        val lon: Double,
        val alt: Double,
        val speedMps: Double,
        val headingDeg: Double,
        val lastFixMs: Long
    )

    private fun buildNotif(text: String): Notification {
        val mgr = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        val ch = NotificationChannel(channelId, "AC EVO Live GPS", NotificationManager.IMPORTANCE_LOW)
        mgr.createNotificationChannel(ch)
        return Notification.Builder(this, channelId)
            .setContentTitle("AC EVO Live GPS")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setOngoing(true)
            .build()
    }

    override fun onDestroy() {
        isRunning = false
        for (p in activeProviders) {
            try { lm.removeTestProvider(p) } catch (_: Exception) {}
        }
        activeProviders.clear()
        emit(false, "STOPPED")
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}