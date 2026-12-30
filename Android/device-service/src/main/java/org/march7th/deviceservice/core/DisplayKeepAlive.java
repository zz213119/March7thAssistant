package org.march7th.deviceservice.core;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;

import org.json.JSONException;
import org.json.JSONObject;

/** 只维持当前虚拟屏的独立显示组。与实体面板、系统自动唤醒和取帧线程相互独立。 */
final class DisplayKeepAlive implements Runnable, AutoCloseable {
    private static final long INTERVAL_MS = 4_000;
    private static final long LOCK_TIMEOUT_MS = 20 * 60_000L;

    interface Platform {
        int groupId(int displayId) throws ReflectiveOperationException;
        void acquire(int displayId, long timeoutMs) throws ReflectiveOperationException;
        void release();
        void userActivity(int displayId) throws ReflectiveOperationException;
        long uptimeMs();
        boolean schedule(Runnable task, long delayMs);
        void cancel(Runnable task);
    }

    private static final class AndroidPlatform implements Platform {
        private final Handler handler = new Handler(Looper.getMainLooper());
        private PowerManager.WakeLock lock;

        public int groupId(int displayId) throws ReflectiveOperationException {
            return SystemApis.displayGroupId(displayId);
        }

        @SuppressWarnings("deprecation")
        public void acquire(int displayId, long timeoutMs) throws ReflectiveOperationException {
            if (lock == null) {
                // API 33 的 ShellContext 没有底座，仍可通过 IPowerManager 定向刷新活动。
                Context base = ShellContext.get().getBaseContext();
                if (base == null) throw new IllegalStateException("no power service context");
                Context shell;
                try {
                    shell = base.createPackageContext(ShellContext.PACKAGE, 0);
                } catch (android.content.pm.PackageManager.NameNotFoundException e) {
                    throw new IllegalStateException(e);
                }
                PowerManager power = shell.getSystemService(PowerManager.class);
                lock = (PowerManager.WakeLock) PowerManager.class
                        .getMethod("newWakeLock", int.class, String.class, int.class)
                        .invoke(power, PowerManager.SCREEN_BRIGHT_WAKE_LOCK, "m7a:display" + displayId, displayId);
                lock.setReferenceCounted(false);
            }
            lock.acquire(timeoutMs);
        }

        public void release() {
            if (lock != null && lock.isHeld()) lock.release();
        }

        public void userActivity(int displayId) throws ReflectiveOperationException {
            SystemApis.userActivity(displayId, 0);
        }

        public long uptimeMs() { return SystemClock.uptimeMillis(); }
        public boolean schedule(Runnable task, long delayMs) { return handler.postDelayed(task, delayMs); }
        public void cancel(Runnable task) { handler.removeCallbacks(task); }
    }

    private final int displayId;
    private final Platform platform;
    private int groupId = -1;
    private boolean active;
    private boolean lockHeld;
    private long renewAt;
    private boolean activityOk;

    DisplayKeepAlive(int displayId) {
        this(displayId, new AndroidPlatform());
    }

    DisplayKeepAlive(int displayId, Platform platform) {
        this.displayId = displayId;
        this.platform = platform;
    }

    synchronized void start() {
        if (active || displayId <= 0) return;
        try {
            groupId = platform.groupId(displayId);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            Logger.w("cannot check display group for " + displayId, e);
            return;
        }
        // ROM 可能忽略 OWN_DISPLAY_GROUP；不能因此给主屏加亮屏锁。
        if (groupId <= 0) return;
        active = true;
        activityOk = true;
        acquire();
        run();
    }

    private void acquire() {
        try {
            platform.acquire(displayId, LOCK_TIMEOUT_MS);
            lockHeld = true;
            renewAt = platform.uptimeMs() + LOCK_TIMEOUT_MS / 2;
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            Logger.w("display wake lock unavailable for " + displayId, e);
            release();
        }
    }

    @Override
    public synchronized void run() {
        if (!active) return;
        if (lockHeld && platform.uptimeMs() >= renewAt) acquire();
        if (activityOk) {
            try {
                platform.userActivity(displayId);
            } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
                activityOk = false;
                Logger.w("display userActivity unavailable for " + displayId, e);
            }
        }
        if ((!lockHeld && !activityOk) || !platform.schedule(this, INTERVAL_MS)) close();
    }

    synchronized JSONObject status() throws JSONException {
        return new JSONObject().put("display_id", displayId).put("group_id", groupId)
                .put("wake_lock", lockHeld).put("user_activity", activityOk);
    }

    private void release() {
        try {
            platform.release();
        } catch (RuntimeException | LinkageError e) {
            Logger.w("cannot release display wake lock for " + displayId, e);
        }
        lockHeld = false;
    }

    @Override
    public synchronized void close() {
        if (!active) return;
        active = false;
        activityOk = false;
        platform.cancel(this);
        if (lockHeld) release();
    }
}
