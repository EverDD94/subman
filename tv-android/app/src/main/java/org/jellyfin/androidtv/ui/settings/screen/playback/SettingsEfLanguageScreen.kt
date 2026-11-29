package org.jellyfin.androidtv.ui.settings.screen.playback

import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import org.jellyfin.androidtv.R
import org.jellyfin.androidtv.preference.UserSettingPreferences
import org.jellyfin.androidtv.ui.base.Text
import org.jellyfin.androidtv.ui.base.form.Checkbox
import org.jellyfin.androidtv.ui.base.form.RadioButton
import org.jellyfin.androidtv.ui.base.list.ListButton
import org.jellyfin.androidtv.ui.base.list.ListSection
import org.jellyfin.androidtv.ui.navigation.LocalRouter
import org.jellyfin.androidtv.ui.navigation.focus.focusKey
import org.jellyfin.androidtv.ui.settings.Routes
import org.jellyfin.androidtv.ui.settings.compat.rememberPreference
import org.jellyfin.androidtv.ui.settings.composable.SettingsColumn
import org.jellyfin.preference.Preference
import org.koin.compose.koinInject

/** Everflix: languages offered in Ajustes > Reproducción (same list as the Roku and web apps). */
val EF_LANGUAGES = listOf(
	"spa" to "Español", "eng" to "Inglés", "fra" to "Francés", "por" to "Portugués", "ita" to "Italiano",
	"deu" to "Alemán", "jpn" to "Japonés", "kor" to "Coreano", "zho" to "Chino", "rus" to "Ruso",
)

private fun efOptions(which: String): List<Pair<String, String>> = when (which) {
	"audio2" -> listOf("auto" to "Ninguno")
	"subs" -> listOf("auto" to "Automático (español)", "off" to "Sin subtítulos")
	else -> listOf("auto" to "Sin preferencia")
} + EF_LANGUAGES

private fun efTitle(which: String) = when (which) {
	"audio2" -> "Segundo idioma de audio favorito"
	"subs" -> "Idioma de subtítulos favorito"
	else -> "Idioma de audio favorito"
}

private fun efPreference(which: String): Preference<String> = when (which) {
	"audio2" -> UserSettingPreferences.efAudio2
	"subs" -> UserSettingPreferences.efSubs
	else -> UserSettingPreferences.efAudio1
}

fun efLanguageLabel(which: String, value: String) = efOptions(which).firstOrNull { it.first == value }?.second ?: value

/** The language rows shown at the top of the Playback settings screen. */
fun androidx.compose.foundation.lazy.LazyListScope.efLanguageItems() {
	listOf("audio1", "audio2", "subs").forEach { which ->
		item {
			val router = LocalRouter.current
			val prefs = koinInject<UserSettingPreferences>()
			val value by rememberPreference(prefs, efPreference(which))
			ListButton(
				headingContent = { Text(efTitle(which)) },
				captionContent = { Text(efLanguageLabel(which, value)) },
				onClick = { router.push(route = Routes.PLAYBACK_EF_LANGUAGE, parameters = mapOf("which" to which)) },
				modifier = Modifier.focusKey("ef_lang_$which"),
			)
		}
	}
	item {
		val prefs = koinInject<UserSettingPreferences>()
		var original by rememberPreference(prefs, UserSettingPreferences.efAudioOriginal)
		ListButton(
			headingContent = { Text("Si no está el idioma favorito de audio, usar el idioma original") },
			trailingContent = { Checkbox(checked = original != "false") },
			onClick = { original = if (original == "false") "true" else "false" },
			modifier = Modifier.focusKey("ef_lang_original"),
		)
	}
}

@Composable
fun SettingsEfLanguageScreen(which: String) {
	val router = LocalRouter.current
	val prefs = koinInject<UserSettingPreferences>()
	var value by rememberPreference(prefs, efPreference(which))

	SettingsColumn {
		item {
			ListSection(
				overlineContent = { Text(stringResource(R.string.pref_playback).uppercase()) },
				headingContent = { Text(efTitle(which)) },
			)
		}

		items(efOptions(which)) { (code, name) ->
			ListButton(
				headingContent = { Text(name) },
				trailingContent = { RadioButton(checked = value == code) },
				onClick = {
					value = code
					router.back()
				},
				modifier = Modifier.focusKey("ef_lang_${which}_$code", initialFocus = value == code),
			)
		}
	}
}
