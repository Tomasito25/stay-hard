package app.stayhard;

import android.app.AppOpsManager;
import android.app.NotificationManager;
import android.content.Context;
import android.os.PowerManager;
import android.os.Process;
import android.provider.Settings;

/** Los permisos que hacen falta y si están dados. */
final class Permits {
    private Permits() {}

    static boolean usage(Context c) {
        AppOpsManager ops = c.getSystemService(AppOpsManager.class);
        return ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName()) == AppOpsManager.MODE_ALLOWED;
    }

    static boolean overlay(Context c) {
        return Settings.canDrawOverlays(c);
    }

    static boolean battery(Context c) {
        return c.getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(c.getPackageName());
    }

    static boolean notices(Context c) {
        return c.getSystemService(NotificationManager.class).areNotificationsEnabled();
    }

    /** Sin estos dos no se puede contar ni bloquear nada. */
    static boolean enough(Context c) {
        return usage(c) && overlay(c);
    }
}
