package org.jellyfin.androidtv.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.ui.Alignment
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.flow.MutableStateFlow
import org.jellyfin.androidtv.ui.base.Text
import org.jellyfin.sdk.model.api.BaseItemKind

/**
 * Everflix: what the home shows. "all" = Explorar (todo mezclado), "tv" = Series, "movie" = Películas,
 * "fav" = Favoritos (lo marcado con ♥), "later" = Pendientes (lo guardado «Para ver luego»).
 */
object HomeKind {
	val value = MutableStateFlow("all")
	val kinds = listOf("all" to "Explorar", "tv" to "TV Shows", "movie" to "Películas", "fav" to "Favoritos", "later" to "Pendientes")

	fun itemTypes(): Set<BaseItemKind> = when (value.value) {
		"tv" -> setOf(BaseItemKind.SERIES)
		"movie" -> setOf(BaseItemKind.MOVIE)
		else -> setOf(BaseItemKind.SERIES, BaseItemKind.MOVIE)
	}

	fun keeps(kind: String) = value.value == "all" || value.value == kind

	val favorites get() = value.value == "fav"
	val later get() = value.value == "later"
	/** Favoritos o Pendientes: una sola fila, sin lo demás de Inicio */
	val listTab get() = favorites || later
}

/** Menú minimalista de arriba: texto con subrayado, no botones. */
@Composable
fun HomeKindMenu(modifier: Modifier = Modifier, selected: String? = null, onPick: ((String) -> Unit)? = null, showFavorites: Boolean = true) {
	val homeCurrent by HomeKind.value.collectAsState()
	val current = selected ?: homeCurrent
	// Centrado arriba, con una línea fina debajo de las palabras
	Box(modifier.fillMaxWidth().padding(top = 14.dp), contentAlignment = Alignment.TopCenter) {
	Column(Modifier.width(IntrinsicSize.Max)) {
	Row(Modifier.padding(horizontal = 4.dp), horizontalArrangement = Arrangement.spacedBy(28.dp)) {
		for ((kind, label) in HomeKind.kinds.filter { showFavorites || (it.first != "fav" && it.first != "later") }) {
			val source = remember { MutableInteractionSource() }
			val focused by source.collectIsFocusedAsState()
			val on = kind == current
			var w by remember { mutableIntStateOf(0) }
			Column(
				Modifier
					.clickable(interactionSource = source, indication = null) { if (onPick != null) onPick(kind) else HomeKind.value.value = kind }
			) {
				Text(
					text = label,
					color = if (on || focused) Color.White else Color(0x99F4F2EE),
					fontSize = 16.sp,
					fontWeight = FontWeight.SemiBold,
					modifier = Modifier.onSizeChanged { w = it.width },
				)
				Spacer(Modifier.height(5.dp))
				Box(
					Modifier
						.width(with(LocalDensity.current) { w.toDp() })
						.height(1.5.dp)
						.background(if (on) Color(0xFF3D63E0) else if (focused) Color.White else Color.Transparent)
				)
			}
		}
	}
	Box(Modifier.fillMaxWidth().height(0.5.dp).background(Color(0x33FFFFFF)))
	}
	}
}
