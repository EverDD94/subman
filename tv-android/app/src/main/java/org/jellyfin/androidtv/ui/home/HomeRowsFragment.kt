package org.jellyfin.androidtv.ui.home

import android.os.Bundle
import android.view.KeyEvent
import android.view.View
import androidx.leanback.app.RowsSupportFragment
import androidx.leanback.widget.ListRow
import androidx.leanback.widget.OnItemViewClickedListener
import androidx.leanback.widget.OnItemViewSelectedListener
import androidx.leanback.widget.Presenter
import androidx.leanback.widget.Row
import androidx.leanback.widget.RowPresenter
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.flowWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.jellyfin.androidtv.auth.repository.UserRepository
import org.jellyfin.androidtv.constant.CustomMessage
import org.jellyfin.androidtv.constant.HomeSectionType
import org.jellyfin.sdk.model.api.ItemSortBy
import org.jellyfin.androidtv.constant.LiveTvOption
import org.jellyfin.androidtv.constant.QueryType
import org.jellyfin.androidtv.data.model.DataRefreshService
import org.jellyfin.androidtv.data.repository.CustomMessageRepository
import org.jellyfin.androidtv.data.repository.NotificationsRepository
import org.jellyfin.androidtv.data.repository.UserViewsRepository
import org.jellyfin.androidtv.data.service.BackgroundService
import org.jellyfin.androidtv.preference.UserPreferences
import org.jellyfin.androidtv.preference.UserSettingPreferences
import org.jellyfin.androidtv.ui.GridButton
import android.widget.Toast
import org.jellyfin.androidtv.ui.browsing.CompositeClickedListener
import org.jellyfin.androidtv.ui.everflix.DiscoverAsked
import org.jellyfin.androidtv.ui.everflix.DiscoverReload
import org.jellyfin.androidtv.ui.everflix.DiscoverRow
import org.jellyfin.androidtv.ui.presentation.CustomRowHeaderPresenter
import android.widget.TextView
import org.jellyfin.androidtv.ui.everflix.DiscoverTitle
import org.jellyfin.androidtv.ui.everflix.HomeFragmentDiscoverRow
import org.jellyfin.androidtv.ui.everflix.Videotecario
import org.jellyfin.androidtv.ui.browsing.CompositeSelectedListener
import org.jellyfin.androidtv.ui.itemhandling.BaseRowItem
import org.jellyfin.androidtv.ui.itemhandling.ItemLauncher
import org.jellyfin.androidtv.ui.itemhandling.ItemRowAdapter
import org.jellyfin.androidtv.ui.itemhandling.refreshItem
import org.jellyfin.androidtv.ui.navigation.Destinations
import org.jellyfin.androidtv.ui.navigation.NavigationRepository
import org.jellyfin.androidtv.ui.playback.AudioEventListener
import org.jellyfin.androidtv.ui.playback.MediaManager
import org.jellyfin.androidtv.ui.presentation.CardPresenter
import org.jellyfin.androidtv.ui.presentation.MutableObjectAdapter
import org.jellyfin.androidtv.ui.presentation.PositionableListRowPresenter
import org.jellyfin.androidtv.util.KeyProcessor
import org.jellyfin.playback.core.PlaybackManager
import org.jellyfin.sdk.api.client.ApiClient
import org.jellyfin.sdk.api.client.extensions.itemsApi
import org.jellyfin.sdk.model.api.BaseItemKind
import org.jellyfin.sdk.model.api.request.GetItemsRequest
import org.jellyfin.sdk.api.sockets.subscribe
import org.jellyfin.sdk.model.api.LibraryChangedMessage
import org.jellyfin.sdk.model.api.UserDataChangedMessage
import org.koin.android.ext.android.inject
import timber.log.Timber
import kotlin.time.Duration.Companion.seconds

class HomeRowsFragment : RowsSupportFragment(), AudioEventListener, View.OnKeyListener {
	companion object {
		private var lastPicks: List<java.util.UUID> = emptyList()
	}

	private val api by inject<ApiClient>()
	private val backgroundService by inject<BackgroundService>()
	private val playbackManager by inject<PlaybackManager>()
	private val mediaManager by inject<MediaManager>()
	private val notificationsRepository by inject<NotificationsRepository>()
	private val userRepository by inject<UserRepository>()
	private val userPreferences by inject<UserPreferences>()
	private val userSettingPreferences by inject<UserSettingPreferences>()
	private val userViewsRepository by inject<UserViewsRepository>()
	private val dataRefreshService by inject<DataRefreshService>()
	private val customMessageRepository by inject<CustomMessageRepository>()
	private val navigationRepository by inject<NavigationRepository>()
	private val itemLauncher by inject<ItemLauncher>()
	private val keyProcessor by inject<KeyProcessor>()

	private val helper by lazy { HomeFragmentHelper(requireContext(), userRepository, userPreferences) }

	// Data
	private var currentItem: BaseRowItem? = null
	private var currentRow: ListRow? = null
	private var justLoaded = true
	/** Where «Añadir contenido» starts in the rows (-1: not shown). */
	private var discoverStart = -1

	// Special rows
	private val notificationsRow by lazy { NotificationsHomeFragmentRow(lifecycleScope, notificationsRepository) }
	private val nowPlaying by lazy { HomeFragmentNowPlayingRow(lifecycleScope, playbackManager, mediaManager) }

	override fun onCreate(savedInstanceState: Bundle?) {
		super.onCreate(savedInstanceState)

		adapter = MutableObjectAdapter<Row>(PositionableListRowPresenter())

		lifecycleScope.launch(Dispatchers.IO) {
			val currentUser = withTimeout(30.seconds) {
				userRepository.currentUser.filterNotNull().first()
			}

			// Start out with default sections
			val homesections = userSettingPreferences.activeHomesections

			// Make sure the rows are empty
			val rows = mutableListOf<HomeFragmentRow>()

			// Check for coroutine cancellation
			if (!isActive) return@launch

			// Everflix home: what you're watching, picks from your library by what you watch most,
			// what just arrived, and then what's out there that you may not have yet
			// Everflix: Favoritos (menú de arriba) muestra solo lo marcado con ♥, una tarjeta por serie;
			// Pendientes, lo guardado «Para ver luego» que aún no has visto
			if (HomeKind.favorites) {
				rows.add(helper.loadForYou("Favoritos", ItemSortBy.DATE_CREATED, favoritesOnly = true))
			} else if (HomeKind.later) {
				rows.add(helper.loadForYou("Pendientes", ItemSortBy.DATE_CREATED, unwatchedOnly = true, laterOnly = true))
			} else {
				rows.add(helper.loadResumeVideo())
				// "Siguiente" now lives inside "Continuar viendo" (one entry per series)
				// Recomendado para ti: lo que más va con tus gustos (ver forYouPicks). Si tarda, lo de la vez anterior,
				// y se recalcula por detrás para la próxima
				val picks = kotlinx.coroutines.withTimeoutOrNull(2500) { runCatching { helper.forYouPicks(api) }.getOrNull() }
					?: lastPicks.also { launch { runCatching { helper.forYouPicks(api) }.onSuccess { lastPicks = it } } }
				if (picks.isNotEmpty()) {
					lastPicks = picks
					rows.add(helper.loadForYou("Recomendado para ti", ItemSortBy.RANDOM, ids = picks))
				}
				// Without a viewing history: random picks of what you haven't seen (changes every load)
				else rows.add(helper.loadForYou("Recomendado para ti", ItemSortBy.RANDOM, unwatchedOnly = true, ratedOnly = true))
				// Algo al azar: cualquier cosa sin ver de la biblioteca, distinta cada vez
				rows.add(helper.loadForYou("Algo al azar", ItemSortBy.RANDOM, unwatchedOnly = true, ratedOnly = true))
				rows.add(helper.loadForYou("Lo último en tu biblioteca", ItemSortBy.DATE_CREATED, unwatchedOnly = false))
			}
			if (!HomeKind.listTab && currentUser.policy?.enableLiveTvAccess == true && HomeSectionType.LIVE_TV in homesections) {
				rows.add(HomeFragmentLiveTVRow(requireActivity(), userRepository))
				rows.add(helper.loadOnNow())
			}

			// Add sections to layout
			withContext(Dispatchers.Main) {
				val cardPresenter = CardPresenter()

				// Add rows in order
				notificationsRow.addToRowsAdapter(requireContext(), cardPresenter, adapter as MutableObjectAdapter<Row>)
				nowPlaying.addToRowsAdapter(requireContext(), cardPresenter, adapter as MutableObjectAdapter<Row>)
				for (row in rows) row.addToRowsAdapter(requireContext(), cardPresenter, adapter as MutableObjectAdapter<Row>)

				// Wire up Live TV sibling rows so the On Now row removes the buttons row when empty
				@Suppress("UNCHECKED_CAST")
				val rowsAdapter = adapter as MutableObjectAdapter<Row>
				for (i in 0 until rowsAdapter.size()) {
					val listRow = rowsAdapter.get(i) as? ListRow ?: continue
					val itemAdapter = listRow.adapter as? ItemRowAdapter ?: continue
					if (itemAdapter.queryType == QueryType.LiveTvProgram && i > 0) {
						val previousRow = rowsAdapter.get(i - 1)
						if (previousRow != null) itemAdapter.setSiblingRow(previousRow)
					}
				}
			}

			// Rows from outside the library come last and load after the rest, so they never slow the home screen down
			if (HomeKind.listTab) return@launch
			val admin = currentUser.policy?.isAdministrator == true
			// Kept from last time, so it doesn't change on its own; only «Recargar» brings new picks
			val raw = DiscoverReload.cached?.takeIf { it.isNotEmpty() } ?: run {
				val videotecario = Videotecario(api.baseUrl, api.accessToken)
				// The first time Videotecario may still be preparing these rows: try again once
				videotecario.home().ifEmpty { delay(5.seconds); videotecario.home() }.also { if (it.isNotEmpty()) DiscoverReload.cached = it }
			}
			withContext(Dispatchers.Main) { showDiscover(raw, admin) }
		}

		onItemViewClickedListener = CompositeClickedListener().apply {
			registerListener(ItemViewClickedListener())
			registerListener(notificationsRow::onItemClicked)
		}

		onItemViewSelectedListener = CompositeSelectedListener().apply {
			registerListener(ItemViewSelectedListener())
		}

		customMessageRepository.message
			.flowWithLifecycle(lifecycle, Lifecycle.State.RESUMED)
			.onEach { message ->
				when (message) {
					CustomMessage.RefreshCurrentItem -> refreshCurrentItem()
					else -> Unit
				}
			}.launchIn(lifecycleScope)

		lifecycleScope.launch {
			lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
				api.webSocket.subscribe<UserDataChangedMessage>()
					.onEach { refreshRows(force = true, delayed = false) }
					.launchIn(this)

				api.webSocket.subscribe<LibraryChangedMessage>()
					.onEach { refreshRows(force = true, delayed = false) }
					.launchIn(this)
			}
		}

		// Subscribe to Audio messages
		mediaManager.addAudioEventListener(this)
	}

	override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
		super.onViewCreated(view, savedInstanceState)
		verticalGridView?.setOnKeyInterceptListener { event -> onReloadKey(event) }
		lifecycleScope.launch {
			lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
				DiscoverReload.armed.onEach { paintReload() }.launchIn(this)
				DiscoverReload.loading.onEach { paintReload() }.launchIn(this)
			}
		}
	}

	/** The rows from outside the library, under «Añadir contenido»; replaces the ones shown before. */
	private fun showDiscover(raw: List<DiscoverRow>, admin: Boolean) {
		@Suppress("UNCHECKED_CAST")
		val rowsAdapter = adapter as? MutableObjectAdapter<Row> ?: return
		if (discoverStart in 0 until rowsAdapter.size()) rowsAdapter.removeAt(discoverStart, rowsAdapter.size() - discoverStart)
		val rows = raw.map { it.copy(titles = it.titles.filter { t -> HomeKind.keeps(t.kind) }) }.filter { it.titles.isNotEmpty() }
			// the section header ("Añadir contenido" and a thin line) goes only on the first row shown
			.mapIndexed { i, r -> if (i == 0) r.copy(section = r.section.ifBlank { "Añadir contenido" }) else r.copy(section = "") }
		if (rows.isEmpty()) {
			discoverStart = -1
			return
		}
		discoverStart = rowsAdapter.size()
		val cardPresenter = CardPresenter()
		for (row in rows) HomeFragmentDiscoverRow(row, admin).addToRowsAdapter(requireContext(), cardPresenter, rowsAdapter)
	}

	/**
	 * «Recargar» sits in the header of the first «Añadir contenido» row. Up from that row lands on it first;
	 * OK reloads, down goes back to the cards, up again goes on to the row above.
	 */
	private fun onReloadKey(event: KeyEvent): Boolean {
		if (discoverStart < 0) return false
		val armed = DiscoverReload.armed.value
		val down = event.action == KeyEvent.ACTION_DOWN
		when (event.keyCode) {
			KeyEvent.KEYCODE_DPAD_UP -> {
				if (!armed) {
					if (selectedPosition != discoverStart) return false
					if (down) DiscoverReload.armed.value = true
					return true
				}
				if (down) DiscoverReload.armed.value = false
				return false
			}
			KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_BACK -> {
				if (!armed) return false
				if (!down) DiscoverReload.armed.value = false
				return true
			}
			KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER, KeyEvent.KEYCODE_BUTTON_A -> {
				if (!armed) return false
				if (!down) reloadDiscover()
				return true
			}
			KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> return armed
		}
		return false
	}

	private fun paintReload() {
		if (discoverStart < 0) return
		val holder = getRowViewHolder(discoverStart) ?: return
		holder.headerViewHolder?.view?.findViewWithTag<TextView>("reload")?.let(CustomRowHeaderPresenter::paintReload)
	}

	private fun reloadDiscover() {
		if (DiscoverReload.loading.value) return
		DiscoverReload.loading.value = true
		lifecycleScope.launch {
			val fresh = Videotecario(api.baseUrl, api.accessToken).home()
			DiscoverReload.loading.value = false
			if (fresh.isEmpty()) {
				Toast.makeText(requireContext(), "No se pudo recargar", Toast.LENGTH_SHORT).show()
				return@launch
			}
			DiscoverReload.cached = fresh
			DiscoverReload.armed.value = false
			showDiscover(fresh, userRepository.currentUser.value?.policy?.isAdministrator == true)
			// lo nuevo, desde el principio de la fila
			if (discoverStart >= 0) setSelectedPosition(discoverStart, false)
		}
	}

	override fun onPause() {
		super.onPause()
		DiscoverReload.armed.value = false
	}

	override fun onKey(v: View?, keyCode: Int, event: KeyEvent?): Boolean {
		if (event?.action != KeyEvent.ACTION_UP) return false
		return keyProcessor.handleKey(keyCode, currentItem, activity)
	}

	override fun onResume() {
		super.onResume()

		//React to deletion
		if (currentRow != null && currentItem != null && currentItem?.baseItem != null && currentItem!!.baseItem!!.id == dataRefreshService.lastDeletedItemId) {
			(currentRow!!.adapter as ItemRowAdapter).remove(currentItem)
			currentItem = null
			dataRefreshService.lastDeletedItemId = null
		}

		if (!justLoaded) {
			//Re-retrieve anything that needs it but delay slightly so we don't take away gui landing
			refreshCurrentItem()
			refreshRows()
		} else {
			justLoaded = false
		}

		// Update audio queue
		Timber.i("Updating audio queue in HomeFragment (onResume)")
		nowPlaying.update(requireContext(), adapter as MutableObjectAdapter<Row>)
	}

	override fun onQueueStatusChanged(hasQueue: Boolean) {
		if (activity == null || requireActivity().isFinishing) return

		Timber.i("Updating audio queue in HomeFragment (onQueueStatusChanged)")
		nowPlaying.update(requireContext(), adapter as MutableObjectAdapter<Row>)
	}

	private fun refreshRows(force: Boolean = false, delayed: Boolean = true) {
		lifecycleScope.launch(Dispatchers.IO) {
			if (delayed) delay(1.5.seconds)

			repeat(adapter.size()) { i ->
				val rowAdapter = (adapter[i] as? ListRow)?.adapter as? ItemRowAdapter
				if (force) rowAdapter?.Retrieve()
				else rowAdapter?.ReRetrieveIfNeeded()
			}
		}
	}

	private fun refreshCurrentItem() {
		val adapter = currentRow?.adapter as? ItemRowAdapter ?: return
		val item = currentItem ?: return

		Timber.i("Refresh item ${item.getFullName(requireContext())}")
		adapter.refreshItem(api, this, item)
	}

	override fun onDestroy() {
		super.onDestroy()

		mediaManager.removeAudioEventListener(this)
	}

	/** Already in the library: open it. Not yet: ask first, then download (admin) or request it (everyone else). */
	private fun onDiscoverClicked(title: DiscoverTitle) {
		if (title.have) {
			lifecycleScope.launch {
				val id = withContext(Dispatchers.IO) { runCatching { findOwned(title) }.getOrNull() }
				if (id != null) navigationRepository.navigate(Destinations.itemDetails(id))
				else navigationRepository.navigate(Destinations.search(title.title))
			}
			return
		}
		val admin = userRepository.currentUser.value?.policy?.isAdministrator == true
		if (DiscoverAsked.key(title) in DiscoverAsked.keys.value) {
			Toast.makeText(requireContext(), (if (admin) "Ya está en Descargas: " else "Ya lo pediste: ") + title.title, Toast.LENGTH_SHORT).show()
			return
		}
		android.app.AlertDialog.Builder(requireContext())
			.setTitle(title.title)
			.setMessage("Esto no está en tu biblioteca. " + if (admin) "¿Quieres descargarlo?" else "¿Quieres pedirlo?")
			.setPositiveButton(if (admin) "Sí, descargar" else "Sí, pedirlo") { _, _ ->
				lifecycleScope.launch {
					val error = Videotecario(api.baseUrl, api.accessToken).ask(title)
					if (error == null) DiscoverAsked.keys.value += DiscoverAsked.key(title)
					val done = if (admin) "A descargar: ${title.title}. Aparecerá sola en tu biblioteca." else "Pedido enviado: ${title.title}. Se descargará cuando se apruebe."
					Toast.makeText(requireContext(), error ?: done, Toast.LENGTH_SHORT).show()
				}
			}
			.setNegativeButton("No", null)
			.show()
	}

	/** The library item for a TheMovieDB title we already have: searched by name, preferring the one with its TheMovieDB id. */
	private suspend fun findOwned(title: DiscoverTitle): java.util.UUID? {
		val kind = if (title.kind == "tv") BaseItemKind.SERIES else BaseItemKind.MOVIE
		val found by api.itemsApi.getItems(GetItemsRequest(recursive = true, includeItemTypes = setOf(kind), searchTerm = title.title, fields = setOf(org.jellyfin.sdk.model.api.ItemFields.PROVIDER_IDS), limit = 10))
		val tmdb = title.tmdb.toString()
		return (found.items.firstOrNull { item -> item.providerIds?.any { it.key.equals("Tmdb", true) && it.value == tmdb } == true } ?: found.items.firstOrNull())?.id
	}

	private inner class ItemViewClickedListener : OnItemViewClickedListener {
		override fun onItemClicked(
			itemViewHolder: Presenter.ViewHolder?,
			item: Any?,
			rowViewHolder: RowPresenter.ViewHolder?,
			row: Row?,
		) {
			if (item is GridButton) {
				when (item.id) {
					LiveTvOption.LIVE_TV_GUIDE_OPTION_ID -> navigationRepository.navigate(Destinations.liveTvGuide)
					LiveTvOption.LIVE_TV_SCHEDULE_OPTION_ID -> navigationRepository.navigate(Destinations.liveTvSchedule)
					LiveTvOption.LIVE_TV_RECORDINGS_OPTION_ID -> navigationRepository.navigate(Destinations.liveTvRecordings)
					LiveTvOption.LIVE_TV_SERIES_OPTION_ID -> navigationRepository.navigate(Destinations.liveTvSeriesRecordings)
				}
			}

			if (item is DiscoverTitle) {
				onDiscoverClicked(item)
				return
			}

			if (item !is BaseRowItem) return
			if (row !is ListRow) return
			@Suppress("UNCHECKED_CAST")
			itemLauncher.launch(item, row.adapter as MutableObjectAdapter<Any>, requireContext())
		}
	}

	private inner class ItemViewSelectedListener : OnItemViewSelectedListener {
		override fun onItemSelected(
			itemViewHolder: Presenter.ViewHolder?,
			item: Any?,
			rowViewHolder: RowPresenter.ViewHolder?,
			row: Row?,
		) {
			if (item is DiscoverTitle) {
				// from outside the library: shown big over its own backdrop, as on the Roku
				currentItem = null
				HomeSelection.item.value = null
				HomeSelection.discover.value = item
				backgroundService.setBackgroundUrl(item.backdrop.ifEmpty { item.poster })
			} else if (item !is BaseRowItem) {
				currentItem = null
				HomeSelection.item.value = null
				HomeSelection.discover.value = null
				//fill in default background
				backgroundService.clearBackgrounds()
			} else {
				currentItem = item
				currentRow = row as ListRow
				HomeSelection.discover.value = null

				val itemRowAdapter = row.adapter as? ItemRowAdapter
				itemRowAdapter?.loadMoreItemsIfNeeded(itemRowAdapter.indexOf(item))

				backgroundService.setBackground(item.baseItem)
				HomeSelection.item.value = item.baseItem
			}
		}
	}
}
