package org.jellyfin.androidtv.ui.everflix

import android.os.Bundle
import androidx.activity.compose.BackHandler
import android.view.LayoutInflater
import android.view.ViewGroup
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.animateFloatAsState
import android.widget.ImageView
import org.jellyfin.androidtv.ui.composable.AsyncImage
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.fragment.app.Fragment
import androidx.fragment.compose.content
import coil3.compose.rememberAsyncImagePainter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import org.jellyfin.androidtv.constant.Extras
import org.jellyfin.androidtv.data.repository.ItemRepository
import org.jellyfin.androidtv.ui.base.Text
import org.jellyfin.androidtv.ui.home.HeroDetails
import org.jellyfin.androidtv.ui.navigation.Destinations
import org.jellyfin.androidtv.ui.navigation.NavigationRepository
import org.jellyfin.androidtv.ui.shared.toolbar.MainRail
import org.jellyfin.androidtv.ui.shared.toolbar.MainToolbarActiveButton
import org.jellyfin.sdk.api.client.ApiClient
import org.jellyfin.sdk.api.client.extensions.imageApi
import org.jellyfin.sdk.api.client.extensions.itemsApi
import org.jellyfin.sdk.model.api.BaseItemDto
import org.jellyfin.sdk.model.api.ItemFields
import org.jellyfin.sdk.model.api.BaseItemKind
import org.jellyfin.sdk.model.api.CollectionType
import org.jellyfin.sdk.model.api.ImageType
import org.jellyfin.sdk.model.api.ItemSortBy
import org.jellyfin.sdk.model.api.SortOrder
import org.koin.compose.koinInject
import timber.log.Timber

/**
 * Everflix library screen (Series / Películas), split in two: the focused title fills the top
 * with its images cycling like a preview, and the library is sorted into one row per main genre underneath.
 */
const val EXTRA_ALL = "everflix_all"
const val ALL_SERIES = "series"
const val ALL_MOVIES = "movies"
const val EXTRA_MOOD = "everflix_mood"

/** Género que se muestra entre paréntesis junto a cada clasificación. */
val EVERFLIX_MOOD_GENRE = mapOf(
	"reir" to "Comedia", "accion" to "Acción", "miedo" to "Terror", "aventura" to "Aventura", "futuro" to "Ciencia ficción",
	"magia" to "Fantasía", "intriga" to "Misterio", "crimen" to "Crimen", "nervios" to "Suspense", "amor" to "Romance",
	"llorar" to "Drama", "pensar" to "Documental y política", "dibujos" to "Animación", "familia" to "Familiar",
	"historia" to "Historia", "guerra" to "Bélica", "oeste" to "Western", "musica" to "Música", "real" to "Documental",
)
const val ALL_MOODS = "all"

/** Clasificaciones como las de Descubrir en Videotecario: cada una junta géneros de Jellyfin (películas y series). */
val EVERFLIX_MOODS = listOf(
	Triple("reir", "Reírme a carcajadas", setOf("Comedia", "Comedy")),
	Triple("accion", "Golpes y adrenalina", setOf("Acción", "Action", "Action & Adventure")),
	Triple("miedo", "Pasar miedo", setOf("Terror", "Horror")),
	Triple("aventura", "Irme de viaje sin moverme", setOf("Aventura", "Adventure", "Action & Adventure")),
	Triple("futuro", "Viajar al futuro", setOf("Ciencia ficción", "Science Fiction", "Sci-Fi & Fantasy")),
	Triple("magia", "Creer en la magia", setOf("Fantasía", "Fantasy", "Sci-Fi & Fantasy")),
	Triple("intriga", "Adivinar quién fue", setOf("Misterio", "Mystery")),
	Triple("crimen", "Ver cómo se tuerce la ley", setOf("Crimen", "Crime")),
	Triple("nervios", "Comerme las uñas", setOf("Suspense", "Thriller")),
	Triple("amor", "Enamorarme un poco", setOf("Romance")),
	Triple("llorar", "Llorar un poco", setOf("Drama")),
	Triple("pensar", "Algo que me haga pensar", setOf("Documental", "Documentary", "War & Politics")),
	Triple("dibujos", "Volver a ser niño", setOf("Animación", "Animation")),
	Triple("familia", "Verla con la familia", setOf("Familia", "Family", "Kids")),
	Triple("historia", "Viajar al pasado", setOf("Historia", "History")),
	Triple("guerra", "Sobrevivir a la guerra", setOf("Bélica", "War", "War & Politics")),
	Triple("oeste", "Duelo al sol", setOf("Western")),
	Triple("musica", "Que suene la música", setOf("Música", "Music")),
	Triple("real", "Que sea de verdad", setOf("Documental", "Documentary")),
)
private const val PAGE_SIZE = 300

class LibraryFragment : Fragment() {
	override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, savedInstanceState: Bundle?) = content {
		val library = remember {
			requireArguments().getString(Extras.Folder)?.let { Json.decodeFromString(BaseItemDto.serializer(), it) }
		}
		val allShows = remember { requireArguments().getString(EXTRA_ALL) == ALL_SERIES }
		val mood = remember {
			requireArguments().getString(EXTRA_MOOD)?.let { k ->
				if (k == ALL_MOODS) Triple(ALL_MOODS, "¿Qué te apetece?", emptySet()) else EVERFLIX_MOODS.firstOrNull { it.first == k }
			}
		}
		LibraryScreen(library, allShows, mood)
	}
}

@Composable
private fun LibraryScreen(library: BaseItemDto?, allShows: Boolean, mood: Triple<String, String, Set<String>>? = null) {
	val api = koinInject<ApiClient>()
	val navigationRepository = koinInject<NavigationRepository>()
	// Without a library this is the whole catalogue of one kind (the "Películas" and "Series" menu entries)
	val kinds = when (library?.collectionType) {
		null -> if (mood != null) setOf(BaseItemKind.SERIES, BaseItemKind.MOVIE) else setOf(if (allShows) BaseItemKind.SERIES else BaseItemKind.MOVIE)
		CollectionType.TVSHOWS -> setOf(BaseItemKind.SERIES)
		CollectionType.MOVIES -> setOf(BaseItemKind.MOVIE)
		CollectionType.BOXSETS -> setOf(BaseItemKind.BOX_SET)
		else -> setOf(BaseItemKind.SERIES, BaseItemKind.MOVIE, BaseItemKind.VIDEO)
	}
	val title = library?.name ?: mood?.second ?: if (allShows) "Series" else "Películas"

	var items by remember { mutableStateOf<List<BaseItemDto>>(emptyList()) }
	var current by remember { mutableStateOf<BaseItemDto?>(null) }
	val firstCard = remember { FocusRequester() }

	// The whole library is needed to sort it into genre rows: pages of 300 with the light field set
	LaunchedEffect(library?.id, allShows, mood?.first) {
		if (mood?.first == ALL_MOODS) return@LaunchedEffect
		val all = mutableListOf<BaseItemDto>()
		while (true) {
			val page = withContext(Dispatchers.IO) {
				runCatching {
					api.itemsApi.getItems(
						parentId = library?.id,
						recursive = true,
						includeItemTypes = kinds,
						genres = mood?.third?.takeIf { it.isNotEmpty() },
						sortBy = setOf(ItemSortBy.DATE_CREATED),
						sortOrder = setOf(SortOrder.DESCENDING),
						fields = ItemRepository.browseFields,
						startIndex = all.size,
						limit = PAGE_SIZE,
					).content
				}.onFailure { Timber.w(it, "Failed to load library") }.getOrNull()
			} ?: break
			all += page.items
			if (items.isEmpty()) items = all.toList()
			if (page.items.isEmpty() || all.size >= page.totalRecordCount) break
		}
		// Clasificaciones: orden al azar, mezclado una vez al entrar
		items = if (mood != null) all.shuffled() else all.toList()
		if (items.isNotEmpty()) runCatching { firstCard.requestFocus() }
	}

	// Clasificaciones: Explorar / TV Shows / Películas arriba, como en Inicio
	var moodKind by remember { mutableStateOf("all") }
	val shown = remember(items, moodKind) {
		when (moodKind) {
			"tv" -> items.filter { it.type == BaseItemKind.SERIES }
			"movie" -> items.filter { it.type == BaseItemKind.MOVIE }
			else -> items
		}
	}
	// ¿Qué te apetece?: una petición pequeña por clasificación (40 al azar); cada fila aparece al llegar
	var moodRows by remember { mutableStateOf<List<Pair<String, List<BaseItemDto>>>>(emptyList()) }
	val moodGenres = remember { mutableMapOf<String, Set<String>>() }
	LaunchedEffect(mood?.first, moodKind) {
		if (mood?.first != ALL_MOODS) return@LaunchedEffect
		moodRows = emptyList()
		val types = when (moodKind) {
			"tv" -> setOf(BaseItemKind.SERIES)
			"movie" -> setOf(BaseItemKind.MOVIE)
			else -> setOf(BaseItemKind.SERIES, BaseItemKind.MOVIE)
		}
		var first = true
		for ((key, name, genres) in EVERFLIX_MOODS) {
			val got = withContext(Dispatchers.IO) {
				runCatching {
					api.itemsApi.getItems(
						recursive = true,
						includeItemTypes = types,
						genres = genres,
						sortBy = setOf(ItemSortBy.RANDOM),
						fields = ItemRepository.browseFields,
						limit = 40,
					).content.items
				}.onFailure { Timber.w(it, "Failed to load mood") }.getOrNull()
			}.orEmpty()
			if (got.isNotEmpty()) {
				moodRows = moodRows + ("$name (${EVERFLIX_MOOD_GENRE[key]})" to got)
				moodGenres["$name (${EVERFLIX_MOOD_GENRE[key]})"] = genres
				if (first) {
					first = false
					items = got
					runCatching { firstCard.requestFocus() }
				}
			}
		}
	}
	// «Ver todas»: la cuadrícula con todo lo de un género (título, géneros de Jellyfin, tipos)
	var grid by remember { mutableStateOf<Triple<String, Set<String>, Set<BaseItemKind>>?>(null) }
	// al cerrar la cuadrícula, el foco vuelve a la tarjeta «Ver todas» de la que saliste
	var gridFrom by remember { mutableStateOf<String?>(null) }
	val moreFocus = remember { FocusRequester() }
	LaunchedEffect(grid) { if (grid == null && gridFrom != null) runCatching { moreFocus.requestFocus() } }
	val moodKinds = when (moodKind) {
		"tv" -> setOf(BaseItemKind.SERIES)
		"movie" -> setOf(BaseItemKind.MOVIE)
		else -> kinds
	}
	val rows = remember(shown, moodRows) {
		if (mood?.first == ALL_MOODS) moodRows else genreRows(shown, if (mood != null) "Mezcla" else "Recién añadidas")
	}

	Box(Modifier.fillMaxSize().background(Color(0xFF0B0D12))) {
		current?.let { PreviewBackdrop(api, it) }

		Row(Modifier.fillMaxSize()) {
			MainRail(
				when {
					library != null || mood != null -> MainToolbarActiveButton.None
					allShows -> MainToolbarActiveButton.Series
					else -> MainToolbarActiveButton.Movies
				},
				activeLibrary = library?.id,
				activeMood = mood?.first,
			)

			Column(Modifier.fillMaxSize()) {
				if (mood != null) org.jellyfin.androidtv.ui.home.HomeKindMenu(selected = moodKind, onPick = { moodKind = it }, showFavorites = false)
				Box(Modifier.fillMaxWidth().height(300.dp).padding(start = 24.dp, top = 36.dp)) {
					current?.let { HeroDetails(it, preview = true) }
				}

				// One row per main genre, like Netflix: down changes genre, sideways moves through it
				LazyColumn(
					verticalArrangement = Arrangement.spacedBy(4.dp),
					contentPadding = PaddingValues(bottom = 120.dp),
					modifier = Modifier.fillMaxSize(),
				) {
					itemsIndexed(rows, key = { _, row -> row.first }) { rowIndex, (name, rowItems) ->
						Column {
							Text(
								text = if (mood?.first == ALL_MOODS) name else if (rowIndex == 0) "$title · $name".uppercase() else "$name · ${rowItems.size}".uppercase(),
								color = Color.White.copy(alpha = 0.8f),
								fontSize = 13.sp,
								fontWeight = FontWeight.W800,
								letterSpacing = 1.sp,
								modifier = Modifier.padding(start = 24.dp, top = 6.dp),
							)
							LazyRow(
								horizontalArrangement = Arrangement.spacedBy(20.dp),
								contentPadding = PaddingValues(start = 24.dp, end = 48.dp, top = 10.dp, bottom = 12.dp),
							) {
								// Al principio de cada fila de género, «Ver todas» abre la cuadrícula con todo
								val more = when {
									mood?.first == ALL_MOODS -> moodGenres[name]
									rowIndex == 0 || name == "Más títulos" -> null
									else -> genresOfRow(name, rowItems)
								}
								if (!more.isNullOrEmpty()) item(key = "ver-todas") {
									MoreCard(
										modifier = if (name == gridFrom) Modifier.focusRequester(moreFocus) else Modifier,
										onClick = { gridFrom = name; grid = Triple(name, more, if (mood != null) moodKinds else kinds) },
									)
								}
								itemsIndexed(rowItems, key = { _, it -> it.id }) { index, item ->
									LibraryCard(
										api = api,
										item = item,
										modifier = if (rowIndex == 0 && index == 0) Modifier.focusRequester(firstCard) else Modifier,
										onFocus = { current = item },
										onClick = { navigationRepository.navigate(Destinations.itemDetails(item.id)) },
									)
								}
							}
						}
					}
				}
			}
		}

		grid?.let { (gridTitle, genres, types) ->
			GenreGrid(api, gridTitle, genres, types, library?.id, onClose = { grid = null }) {
				navigationRepository.navigate(Destinations.itemDetails(it.id))
			}
		}
	}
}

/** Los nombres de género tal como los escribe Jellyfin que caen en esta fila (para pedírselos luego). */
private fun genresOfRow(rowName: String, items: List<BaseItemDto>): Set<String> {
	val wanted = GENRE_ROWS.firstOrNull { it.first == rowName }?.second.orEmpty().toSet()
	return items.flatMap { it.genres.orEmpty() }.filter { it.lowercase().trim() in wanted }.toSet()
}

@Composable
private fun MoreCard(modifier: Modifier = Modifier, onClick: () -> Unit) {
	val interaction = remember { MutableInteractionSource() }
	val isFocused by interaction.collectIsFocusedAsState()
	val scale by animateFloatAsState(if (isFocused) 1.08f else 1f, label = "moreScale")
	Box(
		modifier = modifier
			.width(220.dp)
			.aspectRatio(16f / 9f)
			.scale(scale)
			.clip(RoundedCornerShape(8.dp))
			.then(if (isFocused) Modifier.border(3.dp, Color.White, RoundedCornerShape(8.dp)) else Modifier)
			.background(Color(0xFF161A22))
			.clickable(interactionSource = interaction, indication = null, onClick = onClick),
		contentAlignment = Alignment.Center,
	) {
		Text("Ver todas  ›", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.W800)
	}
}

private const val GRID_PAGE = 60

/** Misma ficha de TheMovieDB (o IMDb) y mismo tipo = la misma película o serie. */
private fun copyKey(item: BaseItemDto): String {
	val ids = item.providerIds.orEmpty().mapKeys { it.key.lowercase() }
	return ids["tmdb"]?.takeIf { it.isNotBlank() }?.let { "${item.type}:tmdb:$it" }
		?: ids["imdb"]?.takeIf { it.isNotBlank() }?.let { "${item.type}:imdb:$it" }
		?: "id:${item.id}"
}

/** «Ver todas»: todo lo de un género en cuadrícula (hacia los lados y hacia abajo); carga más al acercarte al final. */
@Composable
private fun GenreGrid(
	api: ApiClient,
	title: String,
	genres: Set<String>,
	types: Set<BaseItemKind>,
	parentId: java.util.UUID?,
	onClose: () -> Unit,
	onOpen: (BaseItemDto) -> Unit,
) {
	BackHandler(onBack = onClose)
	var items by remember(title) { mutableStateOf<List<BaseItemDto>>(emptyList()) }
	var total by remember(title) { mutableIntStateOf(-1) }
	var loading by remember(title) { mutableStateOf(false) }
	// fetched: cuántos ha devuelto Jellyfin; seen: la misma película en varios archivos (copias que
	// Duplicados aún no ha apartado) sale una sola vez
	var fetched by remember(title) { mutableIntStateOf(0) }
	val seen = remember(title) { mutableSetOf<String>() }
	val state = rememberLazyGridState()
	val first = remember { FocusRequester() }
	val nearEnd by remember { derivedStateOf { (state.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= items.size - 18 } }

	LaunchedEffect(title, nearEnd, loading) {
		if (loading || !nearEnd || (total >= 0 && fetched >= total)) return@LaunchedEffect
		loading = true
		val page = withContext(Dispatchers.IO) {
			runCatching {
				api.itemsApi.getItems(
					parentId = parentId,
					recursive = true,
					includeItemTypes = types,
					genres = genres,
					sortBy = setOf(ItemSortBy.PREMIERE_DATE, ItemSortBy.SORT_NAME),
					sortOrder = setOf(SortOrder.DESCENDING),
					fields = ItemRepository.browseFields + ItemFields.PROVIDER_IDS,
					startIndex = fetched,
					limit = GRID_PAGE,
				).content
			}.onFailure { Timber.w(it, "Failed to load genre grid") }.getOrNull()
		}
		if (page == null) { total = fetched } else {
			val wasEmpty = items.isEmpty()
			fetched += page.items.size
			items = items + page.items.filter { seen.add(copyKey(it)) }
			total = if (page.items.isEmpty()) fetched else page.totalRecordCount
			if (wasEmpty && items.isNotEmpty()) { delay(50); runCatching { first.requestFocus() } }
		}
		loading = false
	}

	// el foco no sale de la cuadrícula hacia las filas que quedan debajo
	Column(
		Modifier.fillMaxSize().background(Color(0xFF0B0D12))
			.focusProperties { onExit = { cancelFocusChange() } }
			.focusGroup()
			.padding(start = 48.dp, top = 28.dp, end = 32.dp)
	) {
		Text(title, color = Color.White, fontSize = 28.sp, fontWeight = FontWeight.W800)
		Text(
			if (total < 0) "Cargando…" else if (total == 0) "No hay nada de este género todavía." else "$total títulos · de lo más nuevo a lo más antiguo",
			color = Color(0xFF9AA0AD),
			fontSize = 14.sp,
			modifier = Modifier.padding(top = 4.dp, bottom = 16.dp),
		)
		LazyVerticalGrid(
			columns = GridCells.Fixed(7),
			state = state,
			horizontalArrangement = Arrangement.spacedBy(18.dp),
			verticalArrangement = Arrangement.spacedBy(18.dp),
			contentPadding = PaddingValues(top = 8.dp, bottom = 80.dp, end = 16.dp),
			modifier = Modifier.fillMaxSize(),
		) {
			items(items.size, key = { items[it].id }) { index ->
				val item = items[index]
				PosterCard(api, item, if (index == 0) Modifier.focusRequester(first) else Modifier) { onOpen(item) }
			}
		}
	}
}

@Composable
private fun PosterCard(api: ApiClient, item: BaseItemDto, modifier: Modifier, onClick: () -> Unit) {
	val interaction = remember { MutableInteractionSource() }
	val isFocused by interaction.collectIsFocusedAsState()
	val scale by animateFloatAsState(if (isFocused) 1.06f else 1f, label = "posterScale")
	Column(modifier.scale(scale).clickable(interactionSource = interaction, indication = null, onClick = onClick)) {
		Box(
			Modifier
				.fillMaxWidth()
				.aspectRatio(2f / 3f)
				.clip(RoundedCornerShape(8.dp))
				.then(if (isFocused) Modifier.border(3.dp, Color.White, RoundedCornerShape(8.dp)) else Modifier)
				.background(Color(0xFF161A22)),
		) {
			AsyncImage(
				url = api.imageApi.getItemImageUrl(itemId = item.id, imageType = ImageType.PRIMARY, maxWidth = 300),
				scaleType = ImageView.ScaleType.CENTER_CROP,
				modifier = Modifier.fillMaxSize(),
			)
		}
		Text(
			item.name.orEmpty(),
			color = Color.White.copy(alpha = if (isFocused) 1f else 0.75f),
			fontSize = 12.sp,
			maxLines = 1,
			overflow = TextOverflow.Ellipsis,
			modifier = Modifier.padding(top = 6.dp),
		)
		item.productionYear?.let { Text(it.toString(), color = Color(0xFF9AA0AD), fontSize = 11.sp) }
	}
}

// Main genre (the first one Jellyfin lists) → row. Names come in Spanish or English depending on the server's
// metadata language, and TMDb series use their own combined genres ("Action & Adventure").
private val GENRE_ROWS = listOf(
	"Para reír" to listOf("comedia", "comedy"),
	"Acción y aventura" to listOf("acción", "accion", "action", "aventura", "adventure", "action & adventure"),
	"Para pasar miedo" to listOf("terror", "horror"),
	"Ciencia ficción y fantasía" to listOf("ciencia ficción", "ciencia ficcion", "science fiction", "sci-fi", "fantasía", "fantasia", "fantasy", "sci-fi & fantasy"),
	"Suspense y misterio" to listOf("suspense", "thriller", "misterio", "mystery", "suspenso"),
	"Crimen" to listOf("crimen", "crime"),
	"Para enamorarse" to listOf("romance", "romántica", "romantica"),
	"Drama" to listOf("drama"),
	"Animación" to listOf("animación", "animacion", "animation", "anime"),
	"Para ver en familia" to listOf("familia", "family", "kids", "infantil", "niños"),
	"Historia y guerra" to listOf("historia", "history", "bélica", "belica", "war", "war & politics", "guerra y política"),
	"Del oeste" to listOf("western", "wéstern"),
	"Música" to listOf("música", "musica", "music", "musical"),
	"De verdad" to listOf("documental", "documentary", "reality", "telerrealidad"),
)

/** "Recién añadidas" first, then one row per main genre (largest first), and whatever doesn't fit at the end. */
internal fun genreRows(items: List<BaseItemDto>, first: String = "Recién añadidas"): List<Pair<String, List<BaseItemDto>>> {
	if (items.isEmpty()) return emptyList()
	val byGenre = items.groupBy { item ->
		val genres = item.genres.orEmpty().map { it.lowercase().trim() }
		// The first genre that has a row; usually the very first one, which is the main genre
		genres.firstNotNullOfOrNull { g -> GENRE_ROWS.firstOrNull { g in it.second }?.first } ?: "Más títulos"
	}
	val genreRows = GENRE_ROWS.mapNotNull { (name, _) -> byGenre[name]?.let { name to it } }.sortedByDescending { it.second.size }
	return listOf(first to items.take(30)) + genreRows + listOfNotNull(byGenre["Más títulos"]?.let { "Más títulos" to it })
}

/** Full-width image of the focused title, slowly cycling through its backdrops like a silent preview. */
@Composable
internal fun PreviewBackdrop(api: ApiClient, item: BaseItemDto) {
	val count = item.backdropImageTags?.size ?: 0
	var index by remember(item.id) { mutableIntStateOf(0) }
	LaunchedEffect(item.id, count) {
		while (count > 1) {
			delay(3500)
			index = (index + 1) % count
		}
	}
	val url = if (count > 0) api.imageApi.getItemImageUrl(itemId = item.id, imageType = ImageType.BACKDROP, imageIndex = index, maxWidth = 1920)
	else api.imageApi.getItemImageUrl(itemId = item.id, imageType = ImageType.PRIMARY, maxWidth = 1280)
	val zoom by animateFloatAsState(if (index % 2 == 0) 1f else 1.06f, label = "previewZoom")

	Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
		Crossfade(targetState = url, label = "preview") { target ->
			AsyncImage(
				url = target,
				scaleType = ImageView.ScaleType.CENTER_CROP,
				modifier = Modifier.fillMaxSize().scale(zoom),
			)
		}
		Box(
			Modifier.fillMaxSize().background(
				Brush.horizontalGradient(0f to Color(0xFF0B0D12), 0.35f to Color(0xCC0B0D12), 0.7f to Color.Transparent)
			)
		)
		Box(
			Modifier.fillMaxSize().background(
				Brush.verticalGradient(0.35f to Color.Transparent, 0.62f to Color(0xFF0B0D12))
			)
		)
	}
}

@Composable
private fun LibraryCard(
	api: ApiClient,
	item: BaseItemDto,
	modifier: Modifier = Modifier,
	onFocus: () -> Unit,
	onClick: () -> Unit,
) {
	val interaction = remember { MutableInteractionSource() }
	val isFocused by interaction.collectIsFocusedAsState()
	val scale by animateFloatAsState(if (isFocused) 1.08f else 1f, label = "cardScale")
	val hasBackdrop = !item.backdropImageTags.isNullOrEmpty()
	val url = if (hasBackdrop) api.imageApi.getItemImageUrl(itemId = item.id, imageType = ImageType.BACKDROP, maxWidth = 480)
	else api.imageApi.getItemImageUrl(itemId = item.id, imageType = ImageType.PRIMARY, maxWidth = 480)

	Box(
		modifier = modifier
			.width(220.dp)
			.aspectRatio(16f / 9f)
			.scale(scale)
			.clip(RoundedCornerShape(8.dp))
			.then(if (isFocused) Modifier.border(3.dp, Color.White, RoundedCornerShape(8.dp)) else Modifier)
			.background(Color(0xFF161A22))
			.onFocusChanged { if (it.isFocused) onFocus() }
			.clickable(interactionSource = interaction, indication = null, onClick = onClick),
	) {
		AsyncImage(
			url = url,
			scaleType = ImageView.ScaleType.CENTER_CROP,
			modifier = Modifier.fillMaxSize(),
		)
		Box(Modifier.fillMaxSize().background(Brush.verticalGradient(0.5f to Color.Transparent, 1f to Color(0xCC000000))))
		Text(
			text = (item.name ?: "").uppercase(),
			color = Color.White,
			fontSize = 13.sp,
			fontWeight = FontWeight.W800,
			maxLines = 1,
			overflow = TextOverflow.Ellipsis,
			modifier = Modifier.align(Alignment.BottomStart).padding(10.dp),
		)
	}
}
