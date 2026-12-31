package app.stayhard;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Hablar con el ordenador, por Tailscale. Quién eres lo dice Tailscale: aquí no hay contraseñas. */
final class Link {
    private Link() {}

    static JSONObject sync(JSONObject body) throws IOException, JSONException {
        return new JSONObject(new String(ask("/api/phone/sync", body.toString()), StandardCharsets.UTF_8));
    }

    static byte[] panel() throws IOException {
        return ask("/panel/panel.zip", null);
    }

    private static byte[] ask(String path, String body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(Config.URL + path).openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(15000);
            c.setInstanceFollowRedirects(false);
            if (body != null) {
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                c.setRequestProperty("Origin", Config.URL);
                try (OutputStream out = c.getOutputStream()) {
                    out.write(body.getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = c.getResponseCode();
            if (code != 200) throw new IOException("el ordenador contestó " + code);
            try (InputStream in = c.getInputStream()) {
                return all(in);
            }
        } finally {
            c.disconnect();
        }
    }

    static byte[] all(InputStream in) throws IOException {
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        byte[] piece = new byte[8192];
        for (int n; (n = in.read(piece)) > 0; ) all.write(piece, 0, n);
        return all.toByteArray();
    }
}
