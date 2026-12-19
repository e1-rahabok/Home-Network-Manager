package home.meshmanager;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.os.IBinder;
import android.util.Log;
import org.json.JSONArray;
import org.json.JSONObject;

/** Keeps one request open to the home server while on Wi-Fi and turns new alerts into notifications. */
public class AlertService extends Service {
    private static final int STATUS_ID = 1, SUMMARY_ID = 2;
    private static final long OLD_S = 10 * 60;

    private final Object lock = new Object();
    private volatile Network wifi;
    private volatile boolean stopped;
    private NotificationManager notes;
    private Server server;
    private String shown = "";
    private ConnectivityManager.NetworkCallback callback;

    static void start(Context c) { c.startForegroundService(new Intent(c, AlertService.class)); }

    @Override
    public void onCreate() {
        server = new Server(this);
        notes = getSystemService(NotificationManager.class);
        notes.createNotificationChannel(new NotificationChannel("critical", "Critical alerts", NotificationManager.IMPORTANCE_HIGH));
        notes.createNotificationChannel(new NotificationChannel("other", "Other alerts", NotificationManager.IMPORTANCE_DEFAULT));
        notes.createNotificationChannel(new NotificationChannel("status", "Connection status", NotificationManager.IMPORTANCE_LOW));
        startForeground(STATUS_ID, status("Starting"));
        // No Internet requirement: alerts must still arrive when the Internet is down but Wi-Fi works.
        NetworkRequest req = new NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build();
        callback = new ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(Network n) { setWifi(n); }
            @Override public void onLost(Network n) { if (n.equals(wifi)) setWifi(null); }
        };
        getSystemService(ConnectivityManager.class).registerNetworkCallback(req, callback);
        new Thread(this::loop, "alerts").start();
    }

    @Override public int onStartCommand(Intent i, int flags, int id) { return START_STICKY; }
    @Override public IBinder onBind(Intent i) { return null; }

    @Override
    public void onDestroy() {
        stopped = true;
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(callback);
        synchronized (lock) { lock.notifyAll(); }
    }

    private void setWifi(Network n) {
        synchronized (lock) { wifi = n; lock.notifyAll(); }
    }

    /** Waits, but not if the Wi-Fi changed since the caller looked: that wake-up would otherwise be lost. */
    private void pause(long ms, Network seen) throws InterruptedException {
        synchronized (lock) {
            if (!stopped && wifi == seen) lock.wait(ms);
        }
    }

    private void loop() {
        long backoff = 15000;
        Network verified = null;
        while (!stopped) {
            try {
                Network net = wifi;
                if (net == null) {
                    verified = null;
                    show("Not on Wi-Fi. Alerts arrive only at home.");
                    pause(0, null);
                    continue;
                }
                try {
                    if (!net.equals(verified)) {
                        server.verify(net);
                        verified = net;
                        show("Connected. Watching your mesh.");
                        deliver(server.alerts(net, 0), true);
                    }
                    deliver(server.alerts(net, 50), false);
                    backoff = 15000;
                } catch (Server.NotPaired e) {
                    verified = null;
                    show(e.getMessage() + " Open the app.");
                    pause(5 * 60000, net);
                } catch (Exception e) {
                    Log.w("MeshManager", "no answer: " + e);
                    verified = null;
                    show("Can't reach Home Network Manager, so no alerts right now.");
                    pause(backoff, net);
                    backoff = Math.min(backoff * 2, 5 * 60000);
                }
            } catch (InterruptedException e) {
                return;
            }
        }
    }

    /** After being away, older alerts come as one quiet summary instead of a burst. */
    private void deliver(JSONObject r, boolean catchUp) throws Exception {
        if (stopped) return;
        JSONArray a = r.getJSONArray("alerts");
        int old = 0;
        String lastOld = "";
        for (int i = 0; i < a.length(); i++) {
            JSONObject e = a.getJSONObject(i);
            if (catchUp && r.getDouble("now") - e.getDouble("ts") > OLD_S) {
                old++;
                lastOld = e.getString("message");
                continue;
            }
            boolean critical = "critical".equals(e.getString("severity"));
            notes.notify(100 + (int) (e.getLong("id") % 1000000), build(critical ? "critical" : "other",
                    critical ? "Mesh problem" : "Mesh update", e.getString("message")).setAutoCancel(true)
                    .setWhen((long) (e.getDouble("ts") * 1000)).setShowWhen(true).build());
        }
        if (old > 0) notes.notify(SUMMARY_ID, build("status", old + " earlier alert" + (old == 1 ? "" : "s"),
                "Latest: " + lastOld).setAutoCancel(true).build());
        server.setLastAlert(r.getLong("last_id"));
    }

    private Notification.Builder build(String channel, String title, String text) {
        Intent open = new Intent(this, MainActivity.class).putExtra("page", "events");
        PendingIntent pi = PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, channel).setSmallIcon(R.drawable.ic_mesh).setContentTitle(title)
                .setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text)).setContentIntent(pi);
    }

    private Notification status(String text) { return build("status", "Home Network Manager", text).setOngoing(true).build(); }

    private void show(String text) {
        if (stopped || text.equals(shown)) return;
        shown = text;
        notes.notify(STATUS_ID, status(text));
    }
}
