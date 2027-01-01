package org.jellyfin.androidtv.ui.everflix

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import timber.log.Timber
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder

/** A title from TheMovieDB as Videotecario returns it. */
data class DiscoverTitle(
	val kind: String,
	val tmdb: Int,
	val title: String,
	val year: Int?,
	val poster: String,
	val overview: String,
	val have: Boolean,
	val asked: Boolean,
	/** Not what was typed but close to it: "Did you mean…?" */
	val close: Boolean = false,
	/** Wide image for the home backdrop (empty when TheMovieDB has none). */
	val backdrop: String = "",
	val genres: List<String> = emptyList(),
)

/** A YouTube video as Videotecario returns it (found with yt-dlp, no ads). */
data class YtVideo(val id: String, val title: String, val channel: String, val duration: Int, val thumb: String, val live: Boolean, val channelId: String = "")

data class YtRow(val title: String, val videos: List<YtVideo>)

/** What the player has to open: a direct YouTube stream or one Videotecario joins on the NAS. */
data class YtStream(val url: String, val title: String)

/** A home screen row of titles from TheMovieDB. */
data class DiscoverRow(val title: String, val titles: List<DiscoverTitle>, val section: String = "")

/** Something the others asked for, as the admin sees it. */
data class OthersRequest(
	val kind: String,
	val tmdb: Int,
	val title: String,
	val year: Int?,
	val poster: String,
	val status: String,
	val who: List<String>,
	val state: String = "",
)

/** A row of the download queue. */
data class DownloadRow(
	val title: String,
	val year: Int?,
	val season: Int?,
	val poster: String,
	val state: String,
)

data class AdminView(val requests: List<OthersRequest>, val downloads: List<DownloadRow>)

data class MyRequest(
	val title: String,
	val year: Int?,
	val poster: String,
	val status: String,
	val why: String?,
)

/**
 * Tiny client for Videotecario (subman), which runs on the same NAS as Jellyfin.
 * Titles you search for and don't have are sent as a request: nothing downloads until the owner
 * approves it in Videotecario or Telegram. It signs in with the user's own Jellyfin token, so
 * nobody needs another password and each person's requests carry their name.
 */
class Videotecario(private val jellyfinUrl: String?, private val token: String?) {
	// At home Jellyfin is plain http and Videotecario listens on 8787; from the internet both go
	// through the NAS reverse proxy over https, where Videotecario is on 8921.
	private val derived: String? = jellyfinUrl?.let {
		val uri = runCatching { URI(it) }.getOrNull() ?: return@let null
		val host = uri.host ?: return@let null
		if (uri.scheme == "https") "https://$host:$PROXY_PORT" else "http://$host:$PORT"
	}

	/**
	 * Where Videotecario answers, found like the Roku does: the address that answered last time, else the one
	 * derived from the Jellyfin address, Jellyfin's own LAN address and the NAS, keeping the first that answers.
	 * Without this, a TV that reaches Jellyfin by a name or address where Videotecario does not listen
	 * showed none of the rows from outside the library. Only read off the main thread.
	 */
	private val base: String? get() = resolveBase()

	private fun resolveBase(): String? {
		known?.let { return it }
		// nothing answered a moment ago: do not wait on every call
		if (System.currentTimeMillis() - failedAt < 60_000) return derived
		val candidates = linkedSetOf<String>()
		derived?.let(candidates::add)
		runCatching { localAddress() }.getOrNull()?.let(candidates::add)
		candidates.add(NAS)
		for (b in candidates) if (answers(b)) {
			known = b
			return b
		}
		failedAt = System.currentTimeMillis()
		return derived
	}

	/** Any HTTP answer counts: Videotecario is there (the Roku does the same). */
	private fun answers(base: String): Boolean = runCatching {
		val conn = URL("$base/api/pedir/mine").openConnection() as HttpURLConnection
		conn.connectTimeout = 2500
		conn.readTimeout = 5000
		token?.let { conn.setRequestProperty("X-Emby-Token", it) }
		try { conn.responseCode > 0 } finally { conn.disconnect() }
	}.getOrDefault(false)

	/** Jellyfin's own LAN address (System/Info), with Videotecario's port. */
	private fun localAddress(): String? {
		val server = jellyfinUrl?.trimEnd('/') ?: return null
		val conn = URL("$server/System/Info").openConnection() as HttpURLConnection
		conn.connectTimeout = 2500
		conn.readTimeout = 4000
		token?.let { conn.setRequestProperty("X-Emby-Token", it) }
		val body = try {
			if (conn.responseCode != 200) return null
			conn.inputStream.bufferedReader().use { it.readText() }
		} finally {
			conn.disconnect()
		}
		val local = Json.parseToJsonElement(body).jsonObject["LocalAddress"]?.jsonPrimitive?.contentOrNull ?: return null
		val host = runCatching { URI(local).host }.getOrNull() ?: return null
		return "http://$host:$PORT"
	}

	suspend fun search(query: String): List<DiscoverTitle> = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext emptyList()
		runCatching {
			val url = URL("$base/api/pedir/browse?q=" + URLEncoder.encode(query, "UTF-8"))
			val body = request(url, null) ?: return@runCatching emptyList()
			Json.parseToJsonElement(body).jsonObject["items"].toTitles()
		}.onFailure { Timber.w(it, "Videotecario search failed") }.getOrDefault(emptyList())
	}

	/** Library titles that look like what was typed, with typos ("Did you mean…?"): Jellyfin ids, best first. */
	suspend fun close(query: String): List<String> = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext emptyList()
		runCatching {
			val body = request(URL("$base/api/pedir/close?q=" + URLEncoder.encode(query, "UTF-8")), null) ?: return@runCatching emptyList()
			Json.parseToJsonElement(body).jsonObject["ids"]?.jsonArray.orEmpty().map { it.jsonPrimitive.content }
		}.onFailure { Timber.w(it, "Videotecario close failed") }.getOrDefault(emptyList())
	}

	/** Rows for the home screen from outside the library: this month's releases and what's new on each big platform. */
	suspend fun home(): List<DiscoverRow> = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext emptyList()
		runCatching {
			val body = request(URL("$base/api/pedir/home"), null, readTimeout = 30000) ?: return@runCatching emptyList()
			Json.parseToJsonElement(body).jsonObject["rows"]?.jsonArray.orEmpty().map { it.jsonObject }.map { o ->
				// the first row from outside the library opens the section: above is what you have, below what you could add
				DiscoverRow(o["title"]?.jsonPrimitive?.content.orEmpty(), o["items"].toTitles(),
					o["section"]?.jsonPrimitive?.contentOrNull.orEmpty())
			}.filter { it.titles.isNotEmpty() }
		}.onFailure { Timber.w(it, "Videotecario home failed") }.getOrDefault(emptyList())
	}

	private fun kotlinx.serialization.json.JsonElement?.toTitles(): List<DiscoverTitle> =
		this?.jsonArray.orEmpty().map { it.jsonObject }.mapNotNull { o ->
			val tmdb = o["tmdb"]?.jsonPrimitive?.intOrNull ?: return@mapNotNull null
			DiscoverTitle(
				kind = o["kind"]?.jsonPrimitive?.content ?: "movie",
				tmdb = tmdb,
				title = o["title"]?.jsonPrimitive?.content.orEmpty(),
				year = o["year"]?.jsonPrimitive?.intOrNull,
				poster = o["poster"]?.jsonPrimitive?.contentOrNull.orEmpty(),
				overview = o["overview"]?.jsonPrimitive?.contentOrNull.orEmpty(),
				have = o["have"]?.jsonPrimitive?.booleanOrNull ?: false,
				asked = o["asked"]?.let { it !is kotlinx.serialization.json.JsonNull } ?: false,
				close = o["close"]?.jsonPrimitive?.booleanOrNull ?: false,
				backdrop = o["backdrop"]?.jsonPrimitive?.contentOrNull.orEmpty(),
				genres = runCatching { o["genres"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull } }.getOrNull().orEmpty(),
			)
		}

	/** What this user asked for, newest first, with where each one is (pending, approved, downloading…). */
	suspend fun mine(): List<MyRequest> = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext emptyList()
		runCatching {
			val body = request(URL("$base/api/pedir/mine"), null) ?: return@runCatching emptyList()
			Json.parseToJsonElement(body).jsonObject["items"]?.jsonArray.orEmpty().map { it.jsonObject }.map { o ->
				MyRequest(
					title = o["title"]?.jsonPrimitive?.content.orEmpty(),
					year = o["year"]?.jsonPrimitive?.intOrNull,
					poster = o["poster"]?.jsonPrimitive?.content.orEmpty(),
					status = o["status"]?.jsonPrimitive?.content.orEmpty(),
					why = o["why"]?.jsonPrimitive?.content,
				)
			}
		}.onFailure { Timber.w(it, "Videotecario requests failed") }.getOrDefault(emptyList())
	}

	/** For the admin: what the others asked for and what is downloading. Null if Videotecario is unreachable. */
	suspend fun admin(): AdminView? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base/api/pedir/admin"), null) ?: return@runCatching null
			val root = Json.parseToJsonElement(body).jsonObject
			val requests = root["requests"]?.jsonArray.orEmpty().map { it.jsonObject }.mapNotNull { o ->
				OthersRequest(
					kind = o["kind"]?.jsonPrimitive?.content ?: return@mapNotNull null,
					tmdb = o["tmdb"]?.jsonPrimitive?.intOrNull ?: return@mapNotNull null,
					title = o["title"]?.jsonPrimitive?.content.orEmpty(),
					year = o["year"]?.jsonPrimitive?.intOrNull,
					poster = o["poster"]?.jsonPrimitive?.contentOrNull.orEmpty(),
					status = o["status"]?.jsonPrimitive?.content.orEmpty(),
					who = o["who"]?.jsonArray.orEmpty().map { it.jsonPrimitive.content },
					state = o["state"]?.jsonPrimitive?.contentOrNull.orEmpty(),
				)
			}
			val downloads = root["downloads"]?.jsonArray.orEmpty().map { it.jsonObject }.map { o ->
				DownloadRow(
					title = o["title"]?.jsonPrimitive?.content.orEmpty(),
					year = o["year"]?.jsonPrimitive?.intOrNull,
					season = o["season"]?.jsonPrimitive?.intOrNull,
					poster = o["poster"]?.jsonPrimitive?.contentOrNull.orEmpty(),
					state = o["state"]?.jsonPrimitive?.content.orEmpty(),
				)
			}
			AdminView(requests, downloads)
		}.onFailure { Timber.w(it, "Videotecario admin view failed") }.getOrNull()
	}

	/** The admin approves or rejects what the others asked for. Returns null when it worked. */
	suspend fun decide(request: OthersRequest, accept: Boolean): String? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext "No encuentro Videotecario"
		runCatching {
			val payload = buildJsonObject {
				put("kind", request.kind)
				put("tmdb", request.tmdb)
				put("accept", accept)
			}
			val body = request(URL("$base/api/pedir/decide"), payload) ?: return@runCatching "Videotecario no responde"
			val root = Json.parseToJsonElement(body).jsonObject
			if (root["ok"]?.jsonPrimitive?.booleanOrNull == true) null
			else root["error"]?.jsonPrimitive?.content ?: "No se pudo"
		}.getOrElse { "Videotecario no responde" }
	}

	/** Sends the request for approval (or, for the admin, straight to downloads). Returns null when it worked, or the message to show. */
	/** True when the last [ask] went straight to downloads (admin or a user set to "descarga sin pedir"). */
	@Volatile var lastAskDownloading = false

	suspend fun ask(title: DiscoverTitle): String? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext "No encuentro Videotecario"
		runCatching {
			val payload = buildJsonObject {
				put("item", buildJsonObject {
					put("kind", title.kind)
					put("tmdb", title.tmdb)
					put("title", title.title)
					title.year?.let { put("year", it) }
					put("poster", title.poster)
					put("overview", title.overview)
				})
			}
			val body = request(URL("$base/api/pedir/ask"), payload) ?: return@runCatching "Videotecario no responde"
			val root = Json.parseToJsonElement(body).jsonObject
			lastAskDownloading = root["downloading"]?.jsonPrimitive?.booleanOrNull == true
			if (root["ok"]?.jsonPrimitive?.booleanOrNull == true) null
			else root["error"]?.jsonPrimitive?.content ?: "No se pudo pedir"
		}.getOrElse { "Videotecario no responde" }
	}

	/** What the admin rated this title (2 me encanta, 1 me gusta, -1 no me gusta, null none). Throws when it cannot rate (not admin, no server). */
	suspend fun rating(kind: String, tmdb: Int): Rating = withContext(Dispatchers.IO) {
		val base = base ?: error("no Videotecario")
		val body = request(URL("$base/api/pedir/rating?kind=$kind&tmdb=$tmdb"), null) ?: error("no answer")
		val root = Json.parseToJsonElement(body).jsonObject
		if (root["ok"]?.jsonPrimitive?.booleanOrNull != true) error("not allowed")
		val value = root["rating"]?.jsonPrimitive?.content?.toIntOrNull()
		// asked: ya se respondió «¿Qué te pareció?» alguna vez (aunque fuera quitar): no vuelve a salir sola
		Rating(value, root["asked"]?.jsonPrimitive?.booleanOrNull ?: (value != null && value != 0))
	}

	data class Rating(val value: Int?, val asked: Boolean)

	/** Saves the rating (null removes it). Returns true when it worked. */
	suspend fun rate(kind: String, tmdb: Int, rating: Int?, title: String?, year: Int?): Boolean = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext false
		runCatching {
			val payload = buildJsonObject {
				put("kind", kind)
				put("tmdb", tmdb)
				put("rating", rating)
				title?.let { put("title", it) }
				year?.let { put("year", it) }
			}
			val body = request(URL("$base/api/pedir/rate"), payload) ?: return@runCatching false
			Json.parseToJsonElement(body).jsonObject["ok"]?.jsonPrimitive?.booleanOrNull == true
		}.getOrDefault(false)
	}

	/** Whether the admin follows this title (its new episodes, seasons or saga parts download by themselves). */
	suspend fun following(kind: String, tmdb: Int): Boolean = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext false
		runCatching {
			val body = request(URL("$base/api/pedir/autofollow"), null) ?: return@runCatching false
			val items = Json.parseToJsonElement(body).jsonObject["items"]?.jsonArray ?: return@runCatching false
			items.any {
				val o = it.jsonObject
				o["kind"]?.jsonPrimitive?.content == kind && o["tmdb"]?.jsonPrimitive?.content?.toIntOrNull() == tmdb
			}
		}.getOrDefault(false)
	}

	/** Follows or unfollows. Returns true when it worked. */
	suspend fun follow(kind: String, tmdb: Int, on: Boolean, title: String?, year: Int?): Boolean = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext false
		runCatching {
			val payload = buildJsonObject {
				put("item", buildJsonObject {
					put("kind", kind)
					put("tmdb", tmdb)
					title?.let { put("title", it) }
					year?.let { put("year", it) }
				})
				put("on", on)
			}
			val body = request(URL("$base/api/pedir/autofollow"), payload) ?: return@runCatching false
			Json.parseToJsonElement(body).jsonObject["ok"]?.jsonPrimitive?.booleanOrNull == true
		}.getOrDefault(false)
	}

	/** How the «Pedir subtítulos» request of an item (movie, episode, season or series) is going. */
	data class Subs(val renew: Boolean, val state: String, val done: Int, val total: Int, val langs: List<String> = emptyList()) {
		val busy get() = state == "cola" || state == "buscando"
	}

	suspend fun subs(itemId: String): Subs? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base/api/pedir/subs?item=$itemId"), null) ?: return@runCatching null
			val root = Json.parseToJsonElement(body).jsonObject
			if (root["ok"]?.jsonPrimitive?.booleanOrNull != true) return@runCatching null
			val req = runCatching { root["request"]?.jsonObject }.getOrNull()
			Subs(
				renew = root["renew"]?.jsonPrimitive?.booleanOrNull == true,
				state = req?.get("state")?.jsonPrimitive?.content ?: "",
				done = req?.get("done")?.jsonPrimitive?.content?.toIntOrNull() ?: 0,
				total = req?.get("total")?.jsonPrimitive?.content?.toIntOrNull() ?: 0,
				langs = runCatching { root["langs"]?.jsonArray?.map { it.jsonPrimitive.content } }.getOrNull().orEmpty(),
			)
		}.getOrNull()
	}

	/** Asks Videotecario to look for these subtitles before anything else. Returns true when it was accepted. */
	suspend fun askSubs(itemId: String, renew: Boolean): Boolean = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext false
		runCatching {
			val payload = buildJsonObject {
				put("item", itemId)
				put("renew", renew)
			}
			val body = request(URL("$base/api/pedir/subs"), payload) ?: return@runCatching false
			Json.parseToJsonElement(body).jsonObject["ok"]?.jsonPrimitive?.booleanOrNull == true
		}.getOrDefault(false)
	}

	/** Intro and credits Videotecario marked for this episode: "intro"/"credits" -> (start, end) in seconds. */
	suspend fun skips(itemId: String): Map<String, Pair<Double, Double>> = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext emptyMap()
		runCatching {
			val body = request(URL("$base/api/pedir/skip?id=$itemId"), null, readTimeout = 5000) ?: return@runCatching emptyMap()
			val root = Json.parseToJsonElement(body).jsonObject
			listOf("intro", "credits").mapNotNull { k ->
				val arr = runCatching { root[k]?.jsonArray }.getOrNull() ?: return@mapNotNull null
				val a = arr.getOrNull(0)?.jsonPrimitive?.content?.toDoubleOrNull() ?: return@mapNotNull null
				val b = arr.getOrNull(1)?.jsonPrimitive?.content?.toDoubleOrNull() ?: return@mapNotNull null
				k to (a to b)
			}.toMap()
		}.getOrDefault(emptyMap())
	}

	private fun ytVideo(o: JsonObject) = YtVideo(
		id = o["id"]?.jsonPrimitive?.contentOrNull ?: "",
		title = o["title"]?.jsonPrimitive?.contentOrNull ?: "",
		channel = o["channel"]?.jsonPrimitive?.contentOrNull ?: "",
		duration = o["duration"]?.jsonPrimitive?.intOrNull ?: 0,
		thumb = o["thumb"]?.jsonPrimitive?.contentOrNull ?: "",
		live = o["live"]?.jsonPrimitive?.booleanOrNull == true,
		channelId = o["channel_id"]?.jsonPrimitive?.contentOrNull ?: "",
	)

	/** Whether this person's own YouTube account is linked (only the owner's is). */
	suspend fun ytLinked(): Boolean = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext false
		runCatching {
			val body = request(URL("$base/api/yt/status"), null, readTimeout = 20000) ?: return@runCatching false
			Json.parseToJsonElement(body).jsonObject["linked"]?.jsonPrimitive?.booleanOrNull == true
		}.getOrDefault(false)
	}

	/** A tab: inicio, suscripciones, historial or tarde. Null when it fails. */
	suspend fun ytFeed(tab: String): List<YtVideo>? = ytList("/api/yt/feed?tab=$tab")

	/** Your subscribed channels, as items with no video id (opening one opens the channel). */
	suspend fun ytChannels(): List<YtVideo>? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base/api/yt/channels"), null, readTimeout = 90000) ?: return@runCatching null
			Json.parseToJsonElement(body).jsonObject["items"]?.jsonArray?.map {
				val o = it.jsonObject
				YtVideo("", o["title"]?.jsonPrimitive?.contentOrNull ?: "", "", 0, o["avatar"]?.jsonPrimitive?.contentOrNull ?: "", false,
					o["id"]?.jsonPrimitive?.contentOrNull ?: "")
			}
		}.getOrNull()
	}

	suspend fun ytChannel(channelId: String): List<YtVideo>? = ytList("/api/yt/channel?id=$channelId")

	private suspend fun ytList(path: String): List<YtVideo>? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base$path"), null, readTimeout = 90000) ?: return@runCatching null
			Json.parseToJsonElement(body).jsonObject["items"]?.jsonArray?.map { ytVideo(it.jsonObject) }
		}.onFailure { Timber.w(it, "YouTube") }.getOrNull()
	}

	/** YouTube home rows (recently watched, more from those channels, trending). Null when it fails. */
	suspend fun ytHome(): List<YtRow>? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base/api/yt/home"), null, readTimeout = 60000) ?: return@runCatching null
			Json.parseToJsonElement(body).jsonObject["rows"]?.jsonArray?.map { r ->
				val o = r.jsonObject
				YtRow(o["title"]?.jsonPrimitive?.contentOrNull ?: "", o["items"]?.jsonArray?.map { ytVideo(it.jsonObject) } ?: emptyList())
			}
		}.onFailure { Timber.w(it, "YouTube") }.getOrNull()
	}

	suspend fun ytSearch(query: String): List<YtVideo>? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val q = URLEncoder.encode(query, "UTF-8")
			val body = request(URL("$base/api/yt/search?q=$q"), null, readTimeout = 90000) ?: return@runCatching null
			Json.parseToJsonElement(body).jsonObject["items"]?.jsonArray?.map { ytVideo(it.jsonObject) }
		}.onFailure { Timber.w(it, "YouTube") }.getOrNull()
	}

	/** The stream to play and, in passing, adds it to this person's YouTube history. */
	suspend fun ytPlay(video: YtVideo): YtStream? = withContext(Dispatchers.IO) {
		val base = base ?: return@withContext null
		runCatching {
			val body = request(URL("$base/api/yt/play?id=${video.id}"), null, readTimeout = 60000) ?: return@runCatching null
			val o = Json.parseToJsonElement(body).jsonObject
			val url = o["url"]?.jsonPrimitive?.contentOrNull ?: return@runCatching null
			runCatching {
				request(URL("$base/api/yt/watched"), buildJsonObject {
					put("id", video.id); put("title", video.title); put("channel", video.channel); put("channel_id", video.channelId)
					put("duration", video.duration); put("thumb", video.thumb)
				})
			}
			YtStream(if (url.startsWith("/")) base + url else url, video.title)
		}.onFailure { Timber.w(it, "YouTube") }.getOrNull()
	}

	private fun request(url: URL, payload: JsonObject?, readTimeout: Int = 8000): String? {
		val conn = url.openConnection() as HttpURLConnection
		conn.connectTimeout = 4000
		conn.readTimeout = readTimeout
		token?.let { conn.setRequestProperty("X-Emby-Token", it) }
		if (payload != null) {
			conn.requestMethod = "POST"
			conn.doOutput = true
			conn.setRequestProperty("Content-Type", "application/json")
			conn.outputStream.use { it.write(payload.toString().toByteArray()) }
		}
		return try {
			if (conn.responseCode != 200) null else conn.inputStream.bufferedReader().use { it.readText() }
		} catch (e: java.net.ConnectException) {
			// the address that answered before is gone (other network): look again next time
			known = null
			throw e
		} finally {
			conn.disconnect()
		}
	}

	companion object {
		const val PORT = 8787
		const val PROXY_PORT = 8921
		private const val NAS = "http://192.168.1.121:$PORT"

		@Volatile private var known: String? = null
		@Volatile private var failedAt = 0L
	}
}
