package home.meshmanager;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.TextView;

/** Pairing screen first, then every dashboard page. Alerts come from AlertService. */
public class MainActivity extends Activity {
    private Server server;
    private FrameLayout root;
    private WebView web;
    private String page = "overview";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        server = new Server(this);
        root = new FrameLayout(this);
        root.setOnApplyWindowInsetsListener((v, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets b = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime() | WindowInsets.Type.displayCutout());
                v.setPadding(b.left, b.top, b.right, b.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        setContentView(root);
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0, this::back);
        }
        takePage(getIntent());
        if (server.paired()) open(); else showPairing(null);
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        takePage(i);
        if (server.paired() && i.hasExtra("page")) open();
    }

    private void takePage(Intent i) {
        String p = i.getStringExtra("page");
        if (p != null && p.matches("[a-z]+")) page = p;
    }

    private void back() {
        if (web != null && web.canGoBack()) web.goBack(); else moveTaskToBack(true);
    }

    @SuppressLint("GestureBackNavigation")
    @Override public void onBackPressed() { back(); }

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private LinearLayout column() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(24), dp(40), dp(24), dp(24));
        return l;
    }

    private TextView text(String s, int sp) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setPadding(0, 0, 0, dp(14));
        return t;
    }

    private void show(View v) {
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        root.addView(v, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    }

    private void showPairing(String problem) {
        LinearLayout l = column();
        l.addView(text("Home Network Manager", 26));
        l.addView(text("On the computer that runs the server, open the dashboard, go to Settings and choose \"Pair a phone\".", 16));
        EditText address = new EditText(this);
        address.setHint("Server address, such as 192.168.0.7");
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        EditText code = new EditText(this);
        code.setHint("8-digit code");
        code.setInputType(InputType.TYPE_CLASS_NUMBER);
        TextView msg = text(problem == null ? "" : problem, 15);
        Button go = new Button(this);
        go.setText("Pair");
        l.addView(address);
        l.addView(code);
        l.addView(go);
        l.addView(msg);
        go.setOnClickListener(v -> {
            String base = Server.baseFor(address.getText().toString());
            if (base == null) { msg.setText("Enter the server's home network address, such as 192.168.0.7."); return; }
            go.setEnabled(false);
            msg.setText("Pairing\u2026");
            String c = code.getText().toString();
            new Thread(() -> {
                String error = null;
                try {
                    server.pair(null, base, c, Build.MANUFACTURER + " " + Build.MODEL);
                } catch (Server.NotPaired e) {
                    error = e.getMessage();
                } catch (Exception e) {
                    error = "Can't reach the server. Check the address, and that this phone is on your home Wi-Fi.";
                }
                String shown = error;
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    if (shown == null) { askPermissions(); open(); } else { msg.setText(shown); go.setEnabled(true); }
                });
            }).start();
        });
        show(l);
    }

    private void askPermissions() {
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        else askBattery();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] p, int[] r) {
        super.onRequestPermissionsResult(code, p, r);
        askBattery();
    }

    @SuppressLint("BatteryLife")
    private void askBattery() {
        if (getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName())) return;
        new AlertDialog.Builder(this).setTitle("Get alerts while the phone sleeps")
                .setMessage("Android pauses apps when the screen is off. Allow Home Network Manager to run in the background so alerts arrive on time.")
                .setPositiveButton("Continue", (d, w) -> startActivity(new Intent(
                        Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName()))))
                .setNegativeButton("Not now", null).show();
    }

    private void showProblem(String message) {
        LinearLayout l = column();
        l.setGravity(Gravity.CENTER_VERTICAL);
        l.addView(text("No connection", 24));
        l.addView(text(message, 16));
        Button again = new Button(this);
        again.setText("Try again");
        again.setOnClickListener(v -> open());
        Button forget = new Button(this);
        forget.setText("Pair again");
        forget.setOnClickListener(v -> forget());
        l.addView(again);
        l.addView(forget);
        show(l);
    }

    private void forget() {
        new AlertDialog.Builder(this).setMessage("Remove this phone's connection to the server? You will need a new code.")
                .setPositiveButton("Remove", (d, w) -> {
                    stopService(new Intent(this, AlertService.class));
                    CookieManager.getInstance().removeAllCookies(null);
                    server.forget();
                    showPairing(null);
                }).setNegativeButton("Cancel", null).show();
    }

    private void open() {
        AlertService.start(this);
        LinearLayout l = column();
        l.addView(text("Connecting\u2026", 18));
        show(l);
        new Thread(() -> {
            String error = null;
            try {
                server.verify(null);
            } catch (Server.NotPaired e) {
                error = e.getMessage();
            } catch (Exception e) {
                error = "The server at " + server.base().replace("http://", "") + " did not answer. Check that you are on your home Wi-Fi and the server is running.";
            }
            String shown = error;
            runOnUiThread(() -> {
                if (isDestroyed() || !server.paired()) return;
                if (shown == null) showDashboard(); else showProblem(shown);
            });
        }).start();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void showDashboard() {
        String base = server.base();
        WebView w = new WebView(this);
        w.getSettings().setJavaScriptEnabled(true);
        w.getSettings().setDomStorageEnabled(true);
        w.getSettings().setAllowFileAccess(false);
        w.getSettings().setAllowContentAccess(false);
        w.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return !r.getUrl().toString().startsWith(base + "/"); // never leave the home server
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) root.post(() -> showProblem("The server stopped answering."));
            }
        });
        FrameLayout f = new FrameLayout(this);
        f.addView(w);
        Button menu = new Button(this);
        menu.setText("\u22EE");
        menu.setContentDescription("Menu");
        menu.setBackground(null);
        menu.setTextSize(20);
        menu.setOnClickListener(v -> {
            PopupMenu m = new PopupMenu(this, v);
            m.getMenu().add(0, 1, 0, "Reload");
            m.getMenu().add(0, 2, 1, "Notification settings");
            m.getMenu().add(0, 3, 2, "Pair again");
            m.setOnMenuItemClickListener(i -> {
                if (i.getItemId() == 1) open();
                else if (i.getItemId() == 2) startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
                else forget();
                return true;
            });
            m.show();
        });
        f.addView(menu, new FrameLayout.LayoutParams(dp(48), dp(48), Gravity.TOP | Gravity.END));
        show(f);
        web = w;
        CookieManager.getInstance().setCookie(base, "mesh_token=" + server.token() + "; Path=/; HttpOnly; SameSite=Strict",
                ok -> { if (web == w) w.loadUrl(base + "/#/" + page); });
    }

    @Override
    protected void onPause() { super.onPause(); if (web != null) web.onPause(); }

    @Override
    protected void onResume() { super.onResume(); if (web != null) web.onResume(); }

    @Override
    protected void onDestroy() { super.onDestroy(); if (web != null) { web.destroy(); web = null; } }
}
