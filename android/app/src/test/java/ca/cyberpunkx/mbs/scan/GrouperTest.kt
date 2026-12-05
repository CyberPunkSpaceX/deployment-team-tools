package ca.cyberpunkx.mbs.scan

import org.junit.Assert.assertEquals
import org.junit.Test

class GrouperTest {

    private fun code(v: String, k: Kind, x: Int, y: Int, fmt: String = "CODE_128") =
        Code(v, k, fmt, Box(x.toFloat(), y.toFloat(), x + 300f, y + 50f), confident = true)

    @Test fun singleLabel() {
        val d = Grouper.group(listOf(
            code("SER1", Kind.SERIAL, 0, 0),
            code("00:11:22:33:44:55", Kind.MAC, 0, 80),
            code("MR46", Kind.MODEL, 0, 160),
        ))
        assertEquals(1, d.size)
        assertEquals("SER1", d[0].serial)
        assertEquals("00:11:22:33:44:55", d[0].mac)
        assertEquals("MR46", d[0].model)
    }

    @Test fun twoBoxesSideBySide() {
        // Box A on the left, box B on the right, each with serial + MAC + own model
        val d = Grouper.group(listOf(
            code("SER-B", Kind.SERIAL, 1500, 0),
            code("SER-A", Kind.SERIAL, 0, 0),
            code("AA:AA:AA:AA:AA:AA", Kind.MAC, 0, 90),
            code("BB:BB:BB:BB:BB:BB", Kind.MAC, 1500, 90),
            code("MODEL-A", Kind.MODEL, 0, 180),
            code("MODEL-B", Kind.MODEL, 1500, 180),
        ))
        assertEquals(2, d.size)
        val a = d.first { it.serial == "SER-A" }
        val b = d.first { it.serial == "SER-B" }
        assertEquals("AA:AA:AA:AA:AA:AA", a.mac)
        assertEquals("BB:BB:BB:BB:BB:BB", b.mac)
        assertEquals("MODEL-A", a.model)
        assertEquals("MODEL-B", b.model)
    }

    @Test fun multipackSharesModel() {
        // One model label, four serial/MAC rows (multipack AP box)
        val codes = mutableListOf(code("U6-PRO-5", Kind.MODEL, 0, 0))
        for (i in 0 until 4) {
            codes += code("SN$i", Kind.SERIAL, 0, 100 + i * 100)
            codes += code("00:00:00:00:00:0$i", Kind.MAC, 400, 100 + i * 100)
        }
        val d = Grouper.group(codes)
        assertEquals(4, d.size)
        d.forEachIndexed { i, dev ->
            assertEquals("SN$i", dev.serial)
            assertEquals("00:00:00:00:00:0$i", dev.mac)
            assertEquals("U6-PRO-5", dev.model)
        }
    }

    @Test fun macOnlyAnchors() {
        val d = Grouper.group(listOf(
            code("00:00:00:00:00:01", Kind.MAC, 0, 0),
            code("00:00:00:00:00:02", Kind.MAC, 0, 500),
        ))
        assertEquals(2, d.size)
    }

    @Test fun dedupeKeepsBarcodeOverText() {
        val d = Grouper.dedupe(listOf(
            Code("MR46", Kind.MODEL, "TEXT", null, true),
            Code("MR46", Kind.MODEL, "CODE_128", null, true),
        ))
        assertEquals(1, d.size)
        assertEquals("CODE_128", d[0].format)
    }

    @Test fun extraMacGoesToOther() {
        val d = Grouper.group(listOf(
            code("SER1", Kind.SERIAL, 0, 0),
            code("00:00:00:00:00:01", Kind.MAC, 0, 80),
            code("00:00:00:00:00:02", Kind.MAC, 0, 160),
        ))
        assertEquals(1, d.size)
        assertEquals("00:00:00:00:00:01", d[0].mac)
        assertEquals(1, d[0].other.size)
    }
}
