package ca.cyberpunkx.mbs.scan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClassifierTest {

    private fun box(l: Int, t: Int, r: Int, b: Int) = Box(l.toFloat(), t.toFloat(), r.toFloat(), b.toFloat())
    private fun one(v: String, fmt: String = "CODE_128", b: Box? = null, lines: List<TextLine> = emptyList()) =
        Classifier.classify(RawCode(v, fmt, b), lines).single()

    @Test fun macNormalization() {
        assertEquals("AA:BB:CC:00:11:22", Classifier.normalizeMac("aa-bb-cc-00-11-22"))
        assertEquals("AA:BB:CC:00:11:22", Classifier.normalizeMac("aabb.cc00.1122"))
        assertEquals("AA:BB:CC:00:11:22", Classifier.normalizeMac("AABBCC001122"))
        assertNull(Classifier.normalizeMac("Q2XX-ABCD-1234"))
    }

    @Test fun macByShape() {
        val c = one("F0:9F:C2:12:34:56")
        assertEquals(Kind.MAC, c.kind)
        assertEquals(Kind.MAC, one("F09FC2123456").kind)
    }

    @Test fun allDigitTwelveIsSerialNotMac() {
        assertEquals(Kind.SERIAL, one("123456789012").kind)
    }

    @Test fun upcByFormat() {
        assertEquals(Kind.UPC, one("810010070000", "UPC_A").kind)
        assertEquals(Kind.UPC, one("4048164012345", "EAN_13").kind)
    }

    @Test fun prefixes() {
        one("S/N: FOC1234X0AB").let { assertEquals(Kind.SERIAL, it.kind); assertEquals("FOC1234X0AB", it.value) }
        one("SN Q2XX-AAAA-BBBB").let { assertEquals(Kind.SERIAL, it.kind); assertEquals("Q2XX-AAAA-BBBB", it.value) }
        one("MAC: 00-11-22-33-44-55").let { assertEquals(Kind.MAC, it.kind); assertEquals("00:11:22:33:44:55", it.value) }
        one("PID: C9300-24P").let { assertEquals(Kind.MODEL, it.kind); assertEquals("C9300-24P", it.value) }
        one("1PJL258A").let { assertEquals(Kind.PART, it.kind); assertEquals("JL258A", it.value) }
    }

    @Test fun qrKeyValues() {
        val codes = Classifier.classify(RawCode("SN:ABC123456;MAC:001122AABBCC;MODEL:U6-LR", "QR_CODE", null), emptyList())
        assertEquals(3, codes.size)
        assertEquals("ABC123456", codes.first { it.kind == Kind.SERIAL }.value)
        assertEquals("00:11:22:AA:BB:CC", codes.first { it.kind == Kind.MAC }.value)
        assertEquals("U6-LR", codes.first { it.kind == Kind.MODEL }.value)
    }

    @Test fun labelToTheLeftWins() {
        // "S/N" printed left of the bars: a 12-hex value that would otherwise be called a MAC
        val bars = box(200, 100, 600, 160)
        val lines = listOf(TextLine("S/N", box(120, 110, 180, 150)), TextLine("MAC", box(120, 300, 180, 340)))
        val c = one("F09FC2123456", b = bars, lines = lines)
        assertEquals(Kind.SERIAL, c.kind)
        assertTrue(c.confident)
    }

    @Test fun labelAbove() {
        val bars = box(100, 200, 500, 260)
        val lines = listOf(TextLine("MAC Address", box(100, 160, 260, 190)))
        assertEquals(Kind.MAC, one("123456789012", b = bars, lines = lines).kind)
    }

    @Test fun farAwayLabelIgnored() {
        val bars = box(100, 1000, 500, 1060)
        val lines = listOf(TextLine("Serial", box(100, 100, 200, 130)))
        assertEquals(Kind.SERIAL, one("ABCD12345678X", b = bars, lines = lines).kind) // by shape, not label
        assertEquals(false, one("ABCD12345678X", b = bars, lines = lines).confident)
    }

    @Test fun textFacts() {
        val f = Classifier.textFacts(listOf(TextLine("Model: MR46", null), TextLine("hello", null), TextLine("P/N 600-12345", null)))
        assertEquals(listOf(Kind.MODEL, Kind.PART), f.map { it.kind })
        assertEquals("MR46", f[0].value)
    }

    @Test fun urlsAreOther() {
        assertEquals(Kind.OTHER, one("https://example.com/setup?id=1", "QR_CODE").kind)
    }
}
