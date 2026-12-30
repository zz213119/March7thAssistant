package org.march7th.deviceservice.core;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

public class DisplayKeepAliveTest {
    private static final class FakePlatform implements DisplayKeepAlive.Platform {
        int group = 2;
        long now;
        long timeout;
        int locks, releases, activities;
        boolean denyLock, denyActivity;
        Runnable pending;

        public int groupId(int displayId) {
            assertEquals(8, displayId);
            return group;
        }

        public void acquire(int displayId, long timeoutMs) {
            assertEquals(8, displayId);
            if (denyLock) throw new SecurityException("denied");
            timeout = timeoutMs;
            locks++;
        }

        public void release() { releases++; }

        public void userActivity(int displayId) throws ReflectiveOperationException {
            assertEquals(8, displayId);
            if (denyActivity) throw new NoSuchMethodException("userActivity");
            activities++;
        }

        public long uptimeMs() { return now; }

        public boolean schedule(Runnable task, long delayMs) {
            assertNull(pending);
            assertEquals(4000, delayMs);
            pending = task;
            return true;
        }

        public void cancel(Runnable task) { pending = null; }

        void tick(long time) {
            now = time;
            Runnable task = pending;
            pending = null;
            task.run();
        }
    }

    @Test
    public void targetsOnlyTheVirtualDisplayRenewsAndIgnoresLateCallbacks() throws Exception {
        FakePlatform p = new FakePlatform();
        DisplayKeepAlive keep = new DisplayKeepAlive(8, p);
        keep.start();
        keep.start();
        assertEquals(2, keep.status().getInt("group_id"));
        assertTrue(keep.status().getBoolean("wake_lock"));
        assertEquals(20 * 60_000, p.timeout);
        p.tick(4000);
        assertEquals(1, p.locks);
        assertEquals(2, p.activities);
        p.tick(10 * 60_000);
        assertEquals(2, p.locks);
        Runnable late = p.pending;
        keep.close();
        keep.close();
        late.run();
        assertNull(p.pending);
        assertEquals(1, p.releases);
        assertEquals(3, p.activities);
        assertFalse(keep.status().getBoolean("wake_lock"));
    }

    @Test
    public void skipsPrimarySharedAndUnknownDisplays() {
        FakePlatform p = new FakePlatform();
        new DisplayKeepAlive(0, p).start();
        for (int group : new int[]{0, -1}) {
            p.group = group;
            new DisplayKeepAlive(8, p).start();
        }
        assertEquals(0, p.activities);
        assertEquals(0, p.locks);
        assertNull(p.pending);
    }

    @Test
    public void missingLockOrFailedRenewalDoesNotStopDisplayActivity() throws Exception {
        for (boolean denyAtStart : new boolean[]{true, false}) {
            FakePlatform p = new FakePlatform();
            p.denyLock = denyAtStart;
            try (DisplayKeepAlive keep = new DisplayKeepAlive(8, p)) {
                keep.start();
                p.denyLock = true;
                p.tick(10 * 60_000);
                assertEquals(1, p.releases);
                assertFalse(keep.status().getBoolean("wake_lock"));
                assertTrue(keep.status().getBoolean("user_activity"));
                p.tick(10 * 60_000 + 4000);
                assertEquals(3, p.activities);
            }
            assertNull(p.pending);
        }
    }

    @Test
    public void missingActivityKeepsTheLockButNoSupportStopsScheduling() throws Exception {
        FakePlatform p = new FakePlatform();
        p.denyActivity = true;
        try (DisplayKeepAlive keep = new DisplayKeepAlive(8, p)) {
            keep.start();
            assertFalse(keep.status().getBoolean("user_activity"));
            assertTrue(keep.status().getBoolean("wake_lock"));
            p.tick(10 * 60_000);
            assertEquals(2, p.locks);
            p.denyLock = true;
            p.tick(20 * 60_000);
            assertNull(p.pending);
            assertFalse(keep.status().getBoolean("wake_lock"));
        }
    }
}
