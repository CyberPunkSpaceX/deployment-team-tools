package ca.cyberpunkx.mbs.scan

import kotlin.math.hypot

/**
 * Turns a pile of classified codes from ONE photo into devices.
 *
 * - Every serial number is a device ("anchor"). No serials? MACs become anchors. Neither? One device.
 * - MACs, part numbers and models are married to the nearest anchor that doesn't have one yet
 *   (greedy closest-pair-first, so two boxes side by side don't swap MACs).
 * - A model / part / UPC that appears only ONCE while there are several serials is shared by all
 *   devices: that's the classic multipack box with one model label and 4 serial stickers.
 */
object Grouper {

    fun group(codes: List<Code>): List<Device> {
        val unique = dedupe(codes)
        if (unique.isEmpty()) return emptyList()

        var anchors = unique.filter { it.kind == Kind.SERIAL }
        if (anchors.isEmpty()) anchors = unique.filter { it.kind == Kind.MAC }
        if (anchors.isEmpty()) {
            val d = Device()
            unique.forEach { place(d, it) }
            return listOf(d)
        }

        // Sort anchors top-to-bottom, left-to-right so device #1 is the top-left one
        anchors = anchors.sortedWith(compareBy({ it.box?.cy ?: 0f }, { it.box?.cx ?: 0f }))
        val devices = anchors.map { a -> Device().also { place(it, a) } }
        val rest = unique.filter { it !in anchors }

        for (kind in listOf(Kind.MAC, Kind.SERIAL, Kind.PART, Kind.MODEL, Kind.UPC)) {
            val ofKind = rest.filter { it.kind == kind }
            if (ofKind.isEmpty()) continue
            if (kind != Kind.MAC && kind != Kind.SERIAL && ofKind.map { it.value }.distinct().size == 1 && devices.size > 1) {
                devices.forEach { d -> if (d.get(kind).isBlank()) d.set(kind, ofKind[0].value) }
                continue
            }
            assignGreedy(ofKind, anchors, devices, kind)
        }
        rest.filter { it.kind == Kind.OTHER }.forEach { c ->
            devices[nearest(c, anchors)].let { it.other += c; c.box?.let(it.boxes::add) }
        }
        return devices
    }

    private fun assignGreedy(codes: List<Code>, anchors: List<Code>, devices: List<Device>, kind: Kind) {
        data class Pair3(val ci: Int, val ai: Int, val d: Float)
        val pairs = mutableListOf<Pair3>()
        codes.forEachIndexed { ci, c -> anchors.forEachIndexed { ai, a -> pairs += Pair3(ci, ai, dist(c, a)) } }
        pairs.sortBy { it.d }
        val usedCodes = mutableSetOf<Int>()
        for (p in pairs) {
            if (p.ci in usedCodes) continue
            val dev = devices[p.ai]
            if (dev.get(kind).isNotBlank()) continue
            place(dev, codes[p.ci])
            usedCodes += p.ci
        }
        // Leftovers (more MACs than devices, e.g. a switch with base MAC + mgmt MAC) go to "other" on nearest
        codes.forEachIndexed { ci, c ->
            if (ci !in usedCodes) devices[nearest(c, anchors)].let { it.other += c; c.box?.let(it.boxes::add) }
        }
    }

    private fun place(d: Device, c: Code) {
        if (c.kind == Kind.OTHER || d.get(c.kind).isNotBlank()) d.other += c else d.set(c.kind, c.value)
        c.box?.let(d.boxes::add)
    }

    private fun nearest(c: Code, anchors: List<Code>): Int =
        anchors.indices.minByOrNull { dist(c, anchors[it]) } ?: 0

    private fun dist(a: Code, b: Code): Float {
        val ab = a.box ?: return Float.MAX_VALUE / 4
        val bb = b.box ?: return Float.MAX_VALUE / 4
        // Horizontal distance counts a bit less: label fields are usually laid out in rows/columns
        return hypot((ab.cx - bb.cx) * 0.8f, ab.cy - bb.cy)
    }

    /** Same value seen twice (QR + Code128 of the same serial, or OCR echo) -> keep the most confident. */
    fun dedupe(codes: List<Code>): List<Code> {
        fun score(c: Code) = (if (c.confident) 2 else 0) + (if (c.format != "TEXT") 1 else 0)
        val byValue = LinkedHashMap<String, Code>()
        for (c in codes) {
            val key = c.value.uppercase().filter { it.isLetterOrDigit() }
            if (key.isEmpty()) continue
            val prev = byValue[key]
            if (prev == null || score(c) > score(prev)) byValue[key] = c
        }
        return byValue.values.toList()
    }
}
