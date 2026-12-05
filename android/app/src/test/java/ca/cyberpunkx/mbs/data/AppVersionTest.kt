package ca.cyberpunkx.mbs.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppVersionTest {
    @Test fun newer() {
        assertTrue(AppVersion.isNewer("1.0.22", "1.0.21"))
        assertTrue(AppVersion.isNewer("1.0.100", "1.0.99"))      // numeric, not alphabetical
        assertTrue(AppVersion.isNewer("1.0.5", "0.1.0-dev"))
    }

    @Test fun notNewer() {
        assertFalse(AppVersion.isNewer("1.0.21", "1.0.21"))
        assertFalse(AppVersion.isNewer("1.0.9", "1.0.21"))
        assertFalse(AppVersion.isNewer(null, "1.0.21"))
        assertFalse(AppVersion.isNewer("garbage", "1.0.21"))
    }
}
