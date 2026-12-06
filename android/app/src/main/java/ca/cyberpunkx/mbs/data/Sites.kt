package ca.cyberpunkx.mbs.data

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

data class Room(val id: Long, val name: String)
data class Project(val id: Long, val name: String, val status: String, val photoCount: Int)
data class Site(val id: Long, val name: String, val projects: List<Project>, val rooms: List<Room>)
data class Client(val id: Long, val name: String, val sites: List<Site>)

/** Which client/site/project/room the phone is working in right now. */
data class Selection(
    val clientId: Long = 0, val siteId: Long = 0, val projectId: Long = 0, val roomId: Long = 0,
) {
    fun client(tree: List<Client>) = tree.firstOrNull { it.id == clientId }
    fun site(tree: List<Client>) = client(tree)?.sites?.firstOrNull { it.id == siteId }
    fun project(tree: List<Client>) = site(tree)?.projects?.firstOrNull { it.id == projectId }
    fun room(tree: List<Client>) = site(tree)?.rooms?.firstOrNull { it.id == roomId }

    /** "Acme - HQ - Wi-Fi refresh - Server Room" (what the server will name files) */
    fun label(tree: List<Client>): String =
        listOfNotNull(client(tree)?.name, site(tree)?.name, project(tree)?.name, room(tree)?.name).joinToString(" - ")

    companion object {
        fun load(ctx: Context): Selection {
            val p = ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE)
            return Selection(p.getLong("selClient", 0), p.getLong("selSite", 0), p.getLong("selProject", 0), p.getLong("selRoom", 0))
        }

        fun save(ctx: Context, s: Selection) {
            ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).edit()
                .putLong("selClient", s.clientId).putLong("selSite", s.siteId)
                .putLong("selProject", s.projectId).putLong("selRoom", s.roomId).apply()
        }
    }
}

object TreeCache {
    fun parse(json: String): List<Client> = runCatching {
        val arr = JSONObject(json).getJSONArray("clients")
        (0 until arr.length()).map { i ->
            val c = arr.getJSONObject(i)
            Client(c.getLong("id"), c.getString("name"), c.getJSONArray("sites").map { s ->
                Site(
                    s.getLong("id"), s.getString("name"),
                    s.getJSONArray("projects").map { p ->
                        Project(p.getLong("id"), p.getString("name"), p.optString("status", "active"), p.optInt("photo_count"))
                    },
                    s.getJSONArray("rooms").map { r -> Room(r.getLong("id"), r.getString("name")) },
                )
            })
        }
    }.getOrDefault(emptyList())

    private fun <T> JSONArray.map(f: (JSONObject) -> T): List<T> = (0 until length()).map { f(getJSONObject(it)) }

    fun save(ctx: Context, json: String) =
        ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).edit().putString("tree", json).apply()

    fun raw(ctx: Context): String =
        ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).getString("tree", null) ?: "{\"clients\":[]}"

    fun load(ctx: Context): List<Client> = parse(raw(ctx))

    fun clear(ctx: Context) = ctx.getSharedPreferences("mbs", Context.MODE_PRIVATE).edit().remove("tree").apply()

    /** Add something created offline (temp id) to a tree JSON. kind = clients|sites|projects|rooms. */
    fun addLocal(json: String, kind: String, id: Long, name: String, parentId: Long): String = runCatching {
        val root = JSONObject(json)
        val clients = root.getJSONArray("clients")
        fun all(a: JSONArray) = (0 until a.length()).map { a.getJSONObject(it) }
        val sites = all(clients).flatMap { all(it.getJSONArray("sites")) }
        if (all(clients).any { it.getLong("id") == id } || sites.any { it.getLong("id") == id }) return json
        when (kind) {
            "clients" -> clients.put(JSONObject().put("id", id).put("name", name).put("sites", JSONArray()).put("pending", true))
            "sites" -> all(clients).firstOrNull { it.getLong("id") == parentId }?.getJSONArray("sites")?.put(
                JSONObject().put("id", id).put("name", name).put("projects", JSONArray()).put("rooms", JSONArray()))
            "projects", "rooms" -> sites.firstOrNull { it.getLong("id") == parentId }?.getJSONArray(kind)?.let { arr ->
                if (all(arr).none { it.getLong("id") == id })
                    arr.put(JSONObject().put("id", id).put("name", name).put("status", "active").put("photo_count", 0))
            }
        }
        root.toString()
    }.getOrDefault(json)

    /** Server tree + whatever was created offline and hasn't reached the server yet. */
    fun withPending(json: String, actions: List<JSONObject>, ids: IdMap): String =
        actions.filter { it.optString("type") == "create" && ids.resolve(it.optLong("temp_id")) == null }
            .fold(json) { acc, a -> addLocal(acc, a.optString("kind"), a.optLong("temp_id"), a.optString("name"), ids.current(a.optLong("parent_id"))) }
}
