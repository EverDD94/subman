package org.jellyfin.androidtv.ui.everflix

import org.jellyfin.androidtv.preference.UserSettingPreferences
import org.jellyfin.sdk.model.api.MediaStream
import org.jellyfin.sdk.model.api.MediaStreamType
import org.koin.java.KoinJavaComponent

/**
 * Favourite languages from Ajustes > Reproducción, applied by the player when nothing was picked by hand
 * (e.g. playing from "Continuar viendo" or the next episode). Same rules as the detail screen, Roku and web.
 */
object EfLanguages {
	private fun settings(): UserSettingPreferences? =
		runCatching { KoinJavaComponent.get<UserSettingPreferences>(UserSettingPreferences::class.java) }.getOrNull()

	private fun pref(v: String?) = v?.takeUnless { it.isBlank() || it == "auto" }

	private fun audios(streams: List<MediaStream>?) =
		streams.orEmpty().filter { it.type == MediaStreamType.AUDIO }

	/** Language of the audio track to play, or null to leave it to the server (no favourite set). */
	@JvmStatic
	fun audioLanguage(streams: List<MediaStream>?): String? {
		val s = settings() ?: return null
		val list = audios(streams)
		if (list.isEmpty()) return null
		val p = UserSettingPreferences
		for (fav in listOf(pref(s[p.efAudio1]), pref(s[p.efAudio2]))) {
			if (fav == null) continue
			list.firstOrNull { it.language != null && efSameLang(it.language!!, fav) }?.let { return it.language }
		}
		return null
	}

	/** Index of the audio stream for the favourite language, or null. */
	@JvmStatic
	fun audioIndex(streams: List<MediaStream>?): Int? {
		val lang = audioLanguage(streams) ?: return null
		return audios(streams).firstOrNull { it.language == lang }?.index
	}

	/**
	 * Subtitle stream to show: an index, -1 for none, or null to leave it to the server.
	 * [audioLang] is the language of the audio that will play.
	 */
	@JvmStatic
	fun subtitleIndex(streams: List<MediaStream>?, audioLang: String?): Int? {
		val s = settings() ?: return null
		val subs = streams.orEmpty().filter { it.type == MediaStreamType.SUBTITLE && it.language != null }
		val fav = pref(s[UserSettingPreferences.efSubs])
		if (fav == "off") return -1
		val wanted = fav ?: "spa" // "Automático (español)"
		val match = subs.filter { efSameLang(it.language!!, wanted) }
		// Already hearing that language: only the forced ones (signs, foreign bits), if any
		if (audioLang != null && efSameLang(audioLang, wanted)) return match.firstOrNull { it.isForced }?.index ?: if (fav != null) -1 else null
		val best = match.firstOrNull { !it.isForced && it.isTextSubtitleStream } ?: match.firstOrNull { !it.isForced } ?: match.firstOrNull()
		if (best != null) return best.index
		return if (fav != null) -1 else null
	}
}
