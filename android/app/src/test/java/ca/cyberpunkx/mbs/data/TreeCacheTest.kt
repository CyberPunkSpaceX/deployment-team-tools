package ca.cyberpunkx.mbs.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TreeCacheTest {
    private val base = """{"clients":[{"id":1,"name":"Acme","sites":[{"id":10,"name":"HQ",
        "projects":[{"id":100,"name":"Refresh","status":"active","photo_count":3}],"rooms":[{"id":1000,"name":"IDF 1"}]}]}]}"""

    @Test fun offlineRoomAndProjectShowUpUnderTheirSite() {
        var j = TreeCache.addLocal(base, "rooms", -1, "Basement", 10)
        j = TreeCache.addLocal(j, "projects", -2, "No signal job", 10)
        val site = TreeCache.parse(j).single().sites.single()
        assertEquals(listOf(1000L, -1L), site.rooms.map { it.id })
        assertEquals("No signal job", site.projects.last().name)
    }

    @Test fun offlineSiteUnderOfflineClient() {
        var j = TreeCache.addLocal(base, "clients", -5, "New Co", 0)
        j = TreeCache.addLocal(j, "sites", -6, "Warehouse", -5)
        j = TreeCache.addLocal(j, "rooms", -7, "Cage", -6)
        val c = TreeCache.parse(j).first { it.id == -5L }
        assertEquals("Cage", c.sites.single().rooms.single().name)
    }

    @Test fun addingTwiceOrToAMissingParentChangesNothingBad() {
        val once = TreeCache.addLocal(base, "rooms", -1, "Basement", 10)
        val twice = TreeCache.addLocal(once, "rooms", -1, "Basement", 10)
        assertEquals(2, TreeCache.parse(twice).single().sites.single().rooms.size)
        val orphan = TreeCache.addLocal(base, "rooms", -9, "Nowhere", 999)
        assertTrue(TreeCache.parse(orphan).single().sites.single().rooms.none { it.id == -9L })
    }
}
