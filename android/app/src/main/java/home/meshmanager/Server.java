package home.meshmanager;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Network;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONException;
import org.json.JSONObject;

/** Talks to Home Network Manager on the home network. Addresses outside private ranges are refused. */
final class Server {
    static final class NotPaired extends IOException {
        NotPaired(String m) { super(m); }
    }

    private final SharedPreferences prefs;

    Server(Context c) { prefs = c.getSharedPreferences("server", Context.MODE_PRIVATE); }

    boolean paired() { return prefs.contains("token"); }
    String base() { return prefs.getString("base", ""); }
    String token() { return prefs.getString("token", ""); }
    long lastAlert() { return prefs.getLong("last", 0); }
    void setLastAlert(long id) { prefs.edit().putLong("last", id).apply(); }
    void forget() { prefs.edit().clear().apply(); }

    /** Accepts "192.168.0.7" or "192.168.0.7:8710". Returns null for anything that is not a private IPv4 address. */
    static String baseFor(String typed) {
        String s = typed.trim().replaceFirst("^http://", "").replaceFirst("/.*$", "");
        String[] hp = s.split(":");
        if (hp.length > 2 || !hp[0].matches("\\d{1,3}(\\.\\d{1,3}){3}")) return null;
        try {
            if (!InetAddress.getByName(hp[0]).isSiteLocalAddress()) return null; // numeric, so no DNS lookup
            int port = hp.length == 2 ? Integer.parseInt(hp[1]) : 8710;
            return port < 1 || port > 65535 ? null : "http://" + hp[0] + ":" + port;
        } catch (IOException | NumberFormatException e) {
            return null;
        }
    }

    void pair(Network net, String base, String code, String name) throws IOException, JSONException {
        JSONObject r = request(net, base + "/api/pair", null, new JSONObject().put("code", code).put("name", name), 10000);
        prefs.edit().putString("base", base).putString("id", r.getString("id")).putString("token", r.getString("token"))
                .putLong("last", r.getLong("last_alert_id")).apply();
    }

    /** Proves this is the paired server before the token is sent: another Wi-Fi may use the same address. */
    void verify(Network net) throws IOException, JSONException {
        byte[] b = new byte[24];
        new SecureRandom().nextBytes(b);
        String nonce = hex(b), proof;
        try {
            proof = request(net, base() + "/api/hello?id=" + prefs.getString("id", "") + "&nonce=" + nonce,
                    null, null, 8000).getString("proof");
            String key = hex(MessageDigest.getInstance("SHA-256").digest(token().getBytes(StandardCharsets.UTF_8)));
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
            String want = hex(mac.doFinal(nonce.getBytes(StandardCharsets.UTF_8)));
            if (!MessageDigest.isEqual(want.getBytes(StandardCharsets.UTF_8), proof.getBytes(StandardCharsets.UTF_8)))
                throw new IOException("This is not your Home Network Manager.");
        } catch (GeneralSecurityException e) {
            throw new IOException(e);
        }
    }

    JSONObject alerts(Network net, int wait) throws IOException, JSONException {
        return request(net, base() + "/api/alerts?after=" + lastAlert() + "&wait=" + wait, token(), null, (wait + 15) * 1000);
    }

    private static JSONObject request(Network net, String url, String token, JSONObject body, int readMs)
            throws IOException, JSONException {
        URL u = new URL(url);
        HttpURLConnection c = (HttpURLConnection) (net == null ? u.openConnection() : net.openConnection(u));
        try {
            c.setConnectTimeout(6000);
            c.setReadTimeout(readMs);
            c.setInstanceFollowRedirects(false);
            if (token != null) c.setRequestProperty("Authorization", "Bearer " + token);
            if (body != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.getOutputStream().write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
            int status = c.getResponseCode();
            if (status == 401 || status == 403 || status == 404) {
                throw new NotPaired(body != null ? "Wrong or expired code. Create a new one in Settings on the dashboard."
                        : "This phone is no longer paired.");
            }
            if (status != 200) throw new IOException("The server answered " + status);
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
                return new JSONObject(out.toString("UTF-8"));
            }
        } finally {
            c.disconnect();
        }
    }

    private static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }
}
