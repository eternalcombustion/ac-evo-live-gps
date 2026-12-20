package com.acevolive.gps

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

class MainActivity : AppCompatActivity() {

    private lateinit var ipInput: EditText
    private lateinit var statusLabel: TextView
    private val prefs by lazy { getSharedPreferences("acevo_gps", MODE_PRIVATE) }

    private val permLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        if (hasLocPerm()) startMock()
        else statusLabel.text = "Location permission denied."
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        ipInput = EditText(this).apply {
            hint = "PC IP:47700 (e.g. 192.168.68.88:47700)"
            setText(prefs.getString("pc_addr", "192.168.68.88:47700"))
            isSingleLine = true
        }

        statusLabel = TextView(this).apply {
            text = MockService.statusText
            textSize = 15f
            gravity = Gravity.CENTER
            setPadding(0, 32, 0, 32)
        }

        val startBtn = Button(this).apply {
            text = "START"
            setOnClickListener {
                prefs.edit().putString("pc_addr", ipInput.text.toString().trim()).apply()
                ensurePermsAndStart()
            }
        }
        val stopBtn = Button(this).apply {
            text = "STOP"
            setOnClickListener { stopService(Intent(this@MainActivity, MockService::class.java)) }
        }
        val devBtn = Button(this).apply {
            text = "Open Developer Options"
            setOnClickListener { startActivity(Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)) }
        }
        val mapBtn = Button(this).apply {
            text = "Open Live Map"
            setOnClickListener {
                val raw = ipInput.text.toString().trim().trimEnd('/')
                val host = if (raw.startsWith("http")) raw else "http://$raw"
                prefs.edit().putString("pc_addr", raw).apply()
                startActivity(Intent(this@MainActivity, MapActivity::class.java).putExtra("url", "$host/map"))
            }
        }

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(56, 56, 56, 56)
            addView(ipInput)
            addView(statusLabel)
            addView(startBtn)
            addView(stopBtn)
            addView(mapBtn)
            addView(devBtn)
        }
        setContentView(root)
    }

    override fun onStart() {
        super.onStart()
        renderStatus(MockService.isLive, MockService.statusText)
        MockService.onUpdate = { live, msg -> renderStatus(live, msg) }
    }

    override fun onStop() {
        MockService.onUpdate = null
        super.onStop()
    }

    private fun renderStatus(live: Boolean, msg: String) {
        statusLabel.text = msg
        statusLabel.setTextColor(if (live) Color.parseColor("#16a34a") else Color.GRAY)
    }

    private fun hasLocPerm() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
                ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun ensurePermsAndStart() {
        val needed = mutableListOf(
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            needed.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        val missing = needed.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isEmpty()) startMock() else permLauncher.launch(missing.toTypedArray())
    }

    private fun startMock() {
        val i = Intent(this, MockService::class.java)
            .putExtra(MockService.EXTRA_HOST, ipInput.text.toString().trim())
        ContextCompat.startForegroundService(this, i)
    }
}