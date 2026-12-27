package com.fbmeylis.dziwnystudio

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat

/** Keeps the phone awake and the app alive while a video is made or sent, and says when it is finished. */
class WorkService : Service() {
    private var watching = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("work", "Making videos", NotificationManager.IMPORTANCE_LOW))
        manager.createNotificationChannel(NotificationChannel("done", "Video finished", NotificationManager.IMPORTANCE_DEFAULT))
        startForeground(1, note("work", "Dziwny Studio is working", "", true), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        if (!watching) {
            watching = true
            Thread { watch(manager) }.start()
        }
        return START_NOT_STICKY
    }

    private fun watch(manager: NotificationManager) {
        val since = System.currentTimeMillis() / 1000.0 - 5
        val lock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "studio:work")
        lock.acquire(60 * 60 * 1000L)
        var shown = ""
        var quiet = 0
        while (quiet < 2) {
            val now = Studio.now()
            quiet = if (now.isEmpty()) quiet + 1 else 0
            if (now.isNotEmpty() && now != shown) {
                shown = now
                manager.notify(1, note("work", now.lines()[0], now.lines().getOrElse(1) { "" }, true))
            }
            Thread.sleep(1200)
        }
        if (!MainActivity.visible) Studio.finished(since).forEachIndexed { i, (title, result) -> manager.notify(10 + i, note("done", result, title, false)) }
        if (lock.isHeld) lock.release()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun note(channel: String, title: String, text: String, going: Boolean): Notification =
        NotificationCompat.Builder(this, channel).setSmallIcon(R.drawable.notify).setContentTitle(title).setContentText(text)
            .setOngoing(going).setOnlyAlertOnce(true).setAutoCancel(!going).setColor(getColor(R.color.teal))
            .setProgress(0, 0, going)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .build()
}
