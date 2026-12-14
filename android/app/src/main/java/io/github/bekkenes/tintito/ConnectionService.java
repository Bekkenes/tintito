package io.github.bekkenes.tintito;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/**
 * Keeps the app alive while a MUD is connected.
 *
 * Android freezes or kills apps in the background, which drops the telnet
 * socket a few seconds after you switch to another app. A foreground
 * service with a quiet notification ("Connected to aardwolf.org:4000")
 * keeps the connection open until you disconnect.
 */
public final class ConnectionService extends Service {
  private static final String CHANNEL = "connection";
  private static final int NOTIFICATION_ID = 1;
  private static final String EXTRA_LABEL = "label";
  private static boolean running;

  /** Show the notification for label, or stop the service when null. */
  static void update(Context context, String label) {
    Intent intent = new Intent(context, ConnectionService.class);
    if (label == null) {
      if (running) context.stopService(intent);
      running = false;
      return;
    }
    intent.putExtra(EXTRA_LABEL, label);
    try {
      if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(intent);
      else context.startService(intent);
      running = true;
    } catch (RuntimeException e) {
      // Not allowed right now (app in the background); the connection
      // still works while the app is open.
      running = false;
    }
  }

  @Override
  public int onStartCommand(Intent intent, int flags, int startId) {
    String label = intent == null ? null : intent.getStringExtra(EXTRA_LABEL);
    Notification notification = build(label == null ? "" : label);
    if (Build.VERSION.SDK_INT >= 34) {
      startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
    } else {
      startForeground(NOTIFICATION_ID, notification);
    }
    return START_NOT_STICKY;
  }

  private Notification build(String label) {
    Notification.Builder builder;
    if (Build.VERSION.SDK_INT >= 26) {
      NotificationManager nm = getSystemService(NotificationManager.class);
      NotificationChannel channel = new NotificationChannel(CHANNEL,
          getString(R.string.channel_connection), NotificationManager.IMPORTANCE_LOW);
      channel.setDescription(getString(R.string.channel_connection_description));
      channel.setShowBadge(false);
      nm.createNotificationChannel(channel);
      builder = new Notification.Builder(this, CHANNEL);
    } else {
      builder = new Notification.Builder(this);
      builder.setPriority(Notification.PRIORITY_LOW);
    }
    Intent open = new Intent(this, MainActivity.class)
        .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
    PendingIntent tap = PendingIntent.getActivity(this, 0, open,
        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    return builder
        .setSmallIcon(R.drawable.ic_stat_tintito)
        .setContentTitle(getString(R.string.notification_title))
        .setContentText(getString(R.string.notification_text, label))
        .setContentIntent(tap)
        .setOngoing(true)
        .setShowWhen(false)
        .setCategory(Notification.CATEGORY_SERVICE)
        .build();
  }

  @Override
  public void onTaskRemoved(Intent rootIntent) {
    // Swiping TinTito away from recents ends the session.
    NativeBridge.closeEverything();
    running = false;
    stopSelf();
  }

  @Override
  public void onDestroy() {
    running = false;
    super.onDestroy();
  }

  @Override
  public IBinder onBind(Intent intent) {
    return null;
  }
}
