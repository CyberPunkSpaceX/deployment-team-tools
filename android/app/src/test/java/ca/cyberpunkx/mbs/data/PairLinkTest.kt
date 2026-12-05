package ca.cyberpunkx.mbs.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PairLinkTest {
    @Test fun httpsLinkFromQr() =
        assertEquals("https://tools.cyberpunkx.ca" to "abc_DEF-123", PairLink.parse("https://tools.cyberpunkx.ca/pair-phone#abc_DEF-123"))

    @Test fun keepsPortAndSubpath() =
        assertEquals("http://100.75.255.188:8094/dtt" to "tok", PairLink.parse("http://100.75.255.188:8094/dtt/pair-phone#tok"))

    @Test fun appLink() =
        assertEquals("https://tools.cyberpunkx.ca" to "tok", PairLink.parse("dtt://pair?url=https%3A%2F%2Ftools.cyberpunkx.ca%2F&token=tok"))

    @Test fun rejectsJunk() {
        assertNull(PairLink.parse("https://tools.cyberpunkx.ca/pair-phone"))
        assertNull(PairLink.parse("https://evil.example/somewhere#tok"))
        assertNull(PairLink.parse("dtt://pair?url=javascript%3Aalert(1)&token=x"))
        assertNull(PairLink.parse("dtt://pair?url=https%3A%2F%2Fx"))
        assertNull(PairLink.parse("{\"mbs\":1}"))
        assertNull(PairLink.parse("SN12345"))
    }
}
