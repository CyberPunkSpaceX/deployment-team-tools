package ca.cyberpunkx.mbs.data

/** "1.0.21" style versions (CI names builds 1.0.<run number>). Pure Kotlin for unit tests. */
object AppVersion {
    private fun parts(v: String): List<Int>? =
        Regex("""(\d+)\.(\d+)\.(\d+)""").find(v)?.groupValues?.drop(1)?.map { it.toInt() }

    /** True when [remote] is a newer release than [local]. Dev builds ("0.1.0-dev") always count as older. */
    fun isNewer(remote: String?, local: String): Boolean {
        val r = remote?.let { parts(it) } ?: return false
        val l = parts(local) ?: return true
        for (i in 0 until 3) if (r[i] != l[i]) return r[i] > l[i]
        return false
    }
}
