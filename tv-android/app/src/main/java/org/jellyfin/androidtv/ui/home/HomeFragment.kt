package org.jellyfin.androidtv.ui.home

import androidx.leanback.app.RowsSupportFragment
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.compose.foundation.background
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.ui.unit.dp
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.fragment.app.Fragment
import androidx.fragment.compose.AndroidFragment
import androidx.fragment.compose.content
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.flowWithLifecycle
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onEach
import org.jellyfin.androidtv.auth.repository.ServerRepository
import org.jellyfin.androidtv.auth.repository.SessionRepository
import org.jellyfin.androidtv.data.repository.NotificationsRepository
import org.jellyfin.androidtv.ui.shared.toolbar.MainRail
import org.jellyfin.androidtv.ui.shared.toolbar.MainToolbarActiveButton
import org.koin.android.ext.android.inject

class HomeFragment : Fragment() {
	private val sessionRepository by inject<SessionRepository>()
	private val serverRepository by inject<ServerRepository>()
	private val notificationRepository by inject<NotificationsRepository>()

	override fun onCreateView(
		inflater: LayoutInflater,
		container: ViewGroup?,
		savedInstanceState: Bundle?
	) = content {
		val rowsFocusRequester = remember { FocusRequester() }
		LaunchedEffect(rowsFocusRequester) { rowsFocusRequester.requestFocus() }

		androidx.compose.foundation.layout.Box {
		// Darken the backdrop behind the text on the left and fade its right edge, so the title and synopsis always read
		androidx.compose.foundation.layout.Box(
			Modifier.fillMaxSize().background(
				androidx.compose.ui.graphics.Brush.horizontalGradient(
					0f to androidx.compose.ui.graphics.Color(0xF00B0D12),
					0.45f to androidx.compose.ui.graphics.Color(0x990B0D12),
					0.75f to androidx.compose.ui.graphics.Color.Transparent,
					0.92f to androidx.compose.ui.graphics.Color.Transparent,
					1f to androidx.compose.ui.graphics.Color(0xCC0B0D12),
				)
			)
		)
		Row {
			MainRail(MainToolbarActiveButton.Home)

			Column {
			// Everflix: Explorar / Series / Películas; cambiar de opción vuelve a cargar las filas
			val kind by HomeKind.value.collectAsState()
			HomeKindMenu(Modifier.focusProperties { down = rowsFocusRequester })
			HomeHero(topPadding = 6.dp)

			// The leanback code has its own awful focus handling that doesn't work properly with Compose view inteop to workaround this
			// issue we add custom behavior that only allows focus exit when the current selected row is the first one. Additionally when
			// we do switch the focus, we reset the leanback state so it won't cause weird behavior when focus is regained
			var rowsSupportFragment by remember { mutableStateOf<HomeRowsFragment?>(null) }
			androidx.compose.runtime.key(kind) {
			AndroidFragment<HomeRowsFragment>(
				modifier = Modifier
					.focusGroup()
					.focusRequester(rowsFocusRequester)
					.focusProperties {
						onExit = {
							val isFirstRowSelected = rowsSupportFragment?.selectedPosition?.let { it <= 0 } ?: false
							// Everflix: the menu is on the left, so leaving to the left is always allowed
							if (requestedFocusDirection == FocusDirection.Left && rowsSupportFragment?.isAtRowStart() != false) {
								rowsSupportFragment?.verticalGridView?.clearFocus()
							} else if (requestedFocusDirection == FocusDirection.Left) {
								cancelFocusChange()
							} else if (requestedFocusDirection != FocusDirection.Up || !isFirstRowSelected) {
								cancelFocusChange()
							} else {
								rowsSupportFragment?.selectedPosition = 0
								rowsSupportFragment?.verticalGridView?.clearFocus()
							}
						}
					}
					.fillMaxSize(),
				maxLifecycle = Lifecycle.State.RESUMED,
				onUpdate = { fragment ->
					rowsSupportFragment = fragment
				}
			)
			}
			}
		}
		org.jellyfin.androidtv.ui.everflix.LoadingE()
		}
	}

	override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
		super.onViewCreated(view, savedInstanceState)

		sessionRepository.currentSession
			.flowWithLifecycle(viewLifecycleOwner.lifecycle, Lifecycle.State.STARTED)
			.map { session ->
				if (session == null) null
				else serverRepository.getServer(session.serverId)
			}
			.onEach { server ->
				notificationRepository.updateServerNotifications(server)
			}
			.launchIn(viewLifecycleOwner.lifecycleScope)
	}
}

/** Everflix: the side menu may only be reached from the first card of a row. */
private fun RowsSupportFragment.isAtRowStart(): Boolean {
	val holder = getRowViewHolder(selectedPosition) as? androidx.leanback.widget.ListRowPresenter.ViewHolder ?: return true
	return holder.gridView.selectedPosition <= 0
}
