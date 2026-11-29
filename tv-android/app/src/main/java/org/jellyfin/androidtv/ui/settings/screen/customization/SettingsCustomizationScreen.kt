package org.jellyfin.androidtv.ui.settings.screen.customization

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import org.jellyfin.androidtv.R
import org.jellyfin.androidtv.integration.LeanbackChannelWorker
import org.jellyfin.androidtv.preference.UserPreferences
import org.jellyfin.androidtv.ui.base.Icon
import org.jellyfin.androidtv.ui.base.Text
import org.jellyfin.androidtv.ui.base.form.Checkbox
import org.jellyfin.androidtv.ui.base.list.ListButton
import org.jellyfin.androidtv.ui.base.list.ListSection
import org.jellyfin.androidtv.ui.navigation.LocalRouter
import org.jellyfin.androidtv.ui.navigation.focus.focusKey
import org.jellyfin.androidtv.ui.settings.Routes
import org.jellyfin.androidtv.ui.settings.compat.rememberPreference
import org.jellyfin.androidtv.ui.settings.composable.SettingsColumn
import org.koin.compose.koinInject

@Composable
fun SettingsCustomizationScreen() {
	val context = LocalContext.current
	val router = LocalRouter.current
	val userPreferences = koinInject<UserPreferences>()
	val workManager = koinInject<WorkManager>()
	val leanbackChannelWorkerAvailable = remember(context) { LeanbackChannelWorker.isAvailable(context) }

	SettingsColumn {
		item {
			ListSection(
				overlineContent = { Text(stringResource(R.string.settings).uppercase()) },
				headingContent = { Text(stringResource(R.string.pref_customization)) },
			)
		}

		// Everflix: CUSTOMIZATION_THEME hidden to keep settings simple

		item {
			var clockBehavior by rememberPreference(userPreferences, UserPreferences.clockBehavior)

			ListButton(
				headingContent = { Text(stringResource(R.string.pref_clock_display)) },
				captionContent = { Text(stringResource(clockBehavior.nameRes)) },
				onClick = { router.push(Routes.CUSTOMIZATION_CLOCK) },
				modifier = Modifier.focusKey(Routes.CUSTOMIZATION_CLOCK)
			)
		}

		item {
			var watchedIndicatorBehavior by rememberPreference(userPreferences, UserPreferences.watchedIndicatorBehavior)

			ListButton(
				headingContent = { Text(stringResource(R.string.pref_watched_indicator)) },
				captionContent = { Text(stringResource(watchedIndicatorBehavior.nameRes)) },
				onClick = { router.push(Routes.CUSTOMIZATION_WATCHED_INDICATOR) },
				modifier = Modifier.focusKey(Routes.CUSTOMIZATION_WATCHED_INDICATOR)
			)
		}

		item {
			var backdropBehavior by rememberPreference(userPreferences, UserPreferences.backdropBehavior)

			ListButton(
				headingContent = { Text(stringResource(R.string.lbl_show_backdrop)) },
				captionContent = { Text(stringResource(backdropBehavior.nameRes)) },
				onClick = { router.push(Routes.CUSTOMIZATION_BACKDROP) },
				modifier = Modifier.focusKey(Routes.CUSTOMIZATION_BACKDROP)
			)
		}

		item {
			var seriesThumbnailsEnabled by rememberPreference(userPreferences, UserPreferences.seriesThumbnailsEnabled)

			ListButton(
				headingContent = { Text(stringResource(R.string.lbl_use_series_thumbnails)) },
				trailingContent = { Checkbox(checked = seriesThumbnailsEnabled) },
				captionContent = { Text(stringResource(R.string.lbl_use_series_thumbnails_description)) },
				onClick = { seriesThumbnailsEnabled = !seriesThumbnailsEnabled },
				modifier = Modifier.focusKey("series_thumbnails_enabled")
			)
		}

		item {
			var resumeLatest by rememberPreference(userPreferences, UserPreferences.resumeLatestPerSeries)

			ListButton(
				headingContent = { Text("Continuar viendo: solo el último capítulo") },
				trailingContent = { Checkbox(checked = resumeLatest) },
				captionContent = { Text("De cada serie sale solo el último capítulo que dejaste a medias") },
				onClick = { resumeLatest = !resumeLatest },
				modifier = Modifier.focusKey("ef_resume_latest_per_series")
			)
		}

		if (leanbackChannelWorkerAvailable) item {
			var tvProviderEnabled by rememberPreference(userPreferences, UserPreferences.tvProviderEnabled)

			ListButton(
				headingContent = { Text(stringResource(R.string.tv_provider_enabled)) },
				captionContent = { Text(stringResource(R.string.tv_provider_enabled_description)) },
				trailingContent = { Checkbox(checked = tvProviderEnabled) },
				onClick = {
					tvProviderEnabled = !tvProviderEnabled
					workManager.enqueue(OneTimeWorkRequestBuilder<LeanbackChannelWorker>().build())
				},
				modifier = Modifier.focusKey("leanback_channels_enabled")
			)
		}

		item { ListSection(headingContent = { Text(stringResource(R.string.pref_browsing)) }) }

		item {
			ListButton(
				leadingContent = { Icon(painterResource(R.drawable.ic_grid), contentDescription = null) },
				headingContent = { Text(stringResource(R.string.pref_libraries)) },
				onClick = { router.push(Routes.LIBRARIES) },
				modifier = Modifier.focusKey(Routes.LIBRARIES)
			)
		}

		// Everflix: HOME hidden to keep settings simple
	}
}
