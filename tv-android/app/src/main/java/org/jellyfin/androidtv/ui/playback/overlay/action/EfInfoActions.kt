package org.jellyfin.androidtv.ui.playback.overlay.action

import android.content.Context
import android.view.View
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.jellyfin.androidtv.R
import org.jellyfin.androidtv.ui.everflix.EfPicker
import org.jellyfin.androidtv.ui.everflix.EfTextPanel
import org.jellyfin.androidtv.ui.playback.PlaybackController
import org.jellyfin.androidtv.ui.playback.overlay.CustomPlaybackTransportControlGlue
import org.jellyfin.androidtv.ui.playback.overlay.VideoPlayerAdapter
import org.jellyfin.sdk.api.client.ApiClient
import org.jellyfin.sdk.api.client.extensions.userLibraryApi
import org.jellyfin.sdk.model.api.BaseItemDto
import org.jellyfin.sdk.model.api.MediaStreamType
import org.koin.java.KoinJavaComponent
import timber.log.Timber

/** Shared by the player's «Detalles», «Sinopsis» and «Reparto» buttons (the pills of the Roku player). */
abstract class EfInfoAction(
	context: Context,
	glue: CustomPlaybackTransportControlGlue,
	icon: Int,
) : CustomAction(context, glue) {
	private var panel: EfTextPanel? = null

	init {
		initializeWithIcon(icon)
	}

	abstract val title: String

	/** The lines to show; [full] is the playing item fetched again with overview and people. */
	abstract fun lines(playbackController: PlaybackController, full: BaseItemDto?): List<EfTextPanel.Line>

	open val needsFullItem = true

	override fun handleClickAction(
		playbackController: PlaybackController,
		videoPlayerAdapter: VideoPlayerAdapter,
		context: Context,
		view: View,
	) {
		val item = playbackController.currentlyPlayingItem ?: return
		videoPlayerAdapter.leanbackOverlayFragment.setFading(false)
		MainScope().launch {
			val full = if (!needsFullItem) null else withContext(Dispatchers.IO) {
				runCatching {
					KoinJavaComponent.get<ApiClient>(ApiClient::class.java).userLibraryApi.getItem(itemId = item.id).content
				}.onFailure { Timber.w(it, "Player info") }.getOrNull()
			}
			panel?.dismiss()
			panel = EfTextPanel(context, title, lines(playbackController, full ?: item).ifEmpty {
				listOf(EfTextPanel.Line("", "No hay datos de esto."))
			}, onDismiss = {
				videoPlayerAdapter.leanbackOverlayFragment.setFading(true)
				panel = null
			})
			panel?.show()
		}
	}

	fun dismissPopup() {
		panel?.dismiss()
	}
}

/** «Detalles»: what is playing and how (file, video, audio, subtitles, direct or converted). */
class EfDetailsAction(context: Context, glue: CustomPlaybackTransportControlGlue) : EfInfoAction(context, glue, R.drawable.ic_clapperboard) {
	override val title = "Detalles"
	override val needsFullItem = false

	override fun lines(playbackController: PlaybackController, full: BaseItemDto?): List<EfTextPanel.Line> {
		val source = playbackController.currentMediaSource ?: return emptyList()
		val streams = source.mediaStreams.orEmpty()
		val out = mutableListOf<EfTextPanel.Line>()
		source.container?.let { out += EfTextPanel.Line("Archivo", it.uppercase() + (source.bitrate?.let { b -> " · %.1f Mbps".format(b / 1_000_000.0) } ?: "")) }
		streams.firstOrNull { it.type == MediaStreamType.VIDEO }?.let { v ->
			val size = if (v.width != null && v.height != null) "${v.width}×${v.height}" else null
			out += EfTextPanel.Line("Vídeo", listOfNotNull(v.codec?.uppercase(), size, v.videoRangeType?.serialName?.takeIf { it != "SDR" }).joinToString(" · "))
		}
		val audioIndex = playbackController.audioStreamIndex
		streams.filter { it.type == MediaStreamType.AUDIO }.let { audios ->
			if (audios.isNotEmpty()) {
				val a = audios.firstOrNull { it.index == audioIndex } ?: audios.first()
				val text = listOf(EfPicker.langName(a.language), a.codec?.uppercase().orEmpty(), EfPicker.channels(a.channels)).filter { it.isNotBlank() }.joinToString(" · ")
				out += EfTextPanel.Line("Audio", text + if (audios.size > 1) "  (${audios.size} pistas)" else "")
			}
		}
		val subIndex = playbackController.subtitleStreamIndex
		streams.filter { it.type == MediaStreamType.SUBTITLE }.let { subs ->
			val on = subs.firstOrNull { it.index == subIndex }
			val text = if (on != null) listOf(EfPicker.langName(on.language), on.codec?.uppercase().orEmpty()).filter { it.isNotBlank() }.joinToString(" · ") else "Desactivados"
			if (subs.isNotEmpty()) out += EfTextPanel.Line("Subtítulos", text + "  (${subs.size} disponibles)")
		}
		out += EfTextPanel.Line("Reproducción", if (playbackController.isTranscoding) "Convertida por el servidor" else "Directa (sin convertir)")
		return out
	}
}

/** «Sinopsis»: the title, when it came out and what it is about. */
class EfOverviewAction(context: Context, glue: CustomPlaybackTransportControlGlue) : EfInfoAction(context, glue, R.drawable.ic_info) {
	override val title = "Sinopsis"

	override fun lines(playbackController: PlaybackController, full: BaseItemDto?): List<EfTextPanel.Line> {
		val item = full ?: return emptyList()
		val name = if (item.seriesName != null && item.parentIndexNumber != null && item.indexNumber != null)
			"${item.seriesName} · T${item.parentIndexNumber} · E${item.indexNumber} · ${item.name}" else item.name.orEmpty()
		val premiere = item.premiereDate?.let { "%02d/%02d/%d".format(it.dayOfMonth, it.monthValue, it.year) } ?: item.productionYear?.toString()
		return listOfNotNull(
			EfTextPanel.Line("", name),
			premiere?.let { EfTextPanel.Line("Estreno", it) },
			EfTextPanel.Line("", item.overview?.takeIf { it.isNotBlank() } ?: "No hay sinopsis."),
		)
	}
}

/** «Reparto»: who is in it and who made it. */
class EfCastAction(context: Context, glue: CustomPlaybackTransportControlGlue) : EfInfoAction(context, glue, R.drawable.ic_users) {
	override val title = "Reparto"

	override fun lines(playbackController: PlaybackController, full: BaseItemDto?): List<EfTextPanel.Line> =
		full?.people.orEmpty().take(40).map { p ->
			val role = p.role?.takeIf { it.isNotBlank() } ?: when (p.type.serialName) {
				"Director" -> "Dirección"
				"Writer" -> "Guion"
				"Producer" -> "Producción"
				"Composer" -> "Música"
				"GuestStar" -> "Artista invitado"
				else -> ""
			}
			EfTextPanel.Line(role, p.name.orEmpty())
		}
}
