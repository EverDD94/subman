package org.jellyfin.androidtv.ui.everflix

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.util.TypedValue
import android.view.Gravity
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import org.jellyfin.androidtv.R

/**
 * Everflix side panel with text to read (Detalles, Sinopsis, Reparto in the player), the same look as
 * [EfPicker]. Each line is a [Line]: a small label in blue over its text. Up and down scroll it; Back closes it.
 */
class EfTextPanel(
	private val context: Context,
	private val title: String,
	private val lines: List<Line>,
	private val onDismiss: () -> Unit = {},
) {
	data class Line(val label: String, val text: String)

	private var dialog: Dialog? = null

	private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), context.resources.displayMetrics).toInt()

	fun show() {
		val bold = ResourcesCompat.getFont(context, R.font.archivo_extrabold)
		val semi = ResourcesCompat.getFont(context, R.font.archivo_semibold)
		val panel = LinearLayout(context).apply {
			orientation = LinearLayout.VERTICAL
			setBackgroundColor(Color.parseColor("#F512151C"))
			setPadding(dp(28), dp(44), dp(28), dp(28))
		}
		panel.addView(TextView(context).apply {
			text = title
			typeface = bold
			setTextColor(Color.parseColor("#F4F2EE"))
			setTextSize(TypedValue.COMPLEX_UNIT_SP, 20f)
			setPadding(dp(12), 0, 0, dp(18))
		})
		val list = LinearLayout(context).apply {
			orientation = LinearLayout.VERTICAL
			setPadding(dp(12), 0, dp(12), 0)
		}
		for (line in lines) {
			if (line.label.isNotBlank()) list.addView(TextView(context).apply {
				text = line.label.uppercase()
				typeface = bold
				letterSpacing = 0.08f
				setTextColor(Color.parseColor("#9DB4FF"))
				setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
			})
			list.addView(TextView(context).apply {
				text = line.text
				typeface = semi
				setTextColor(Color.parseColor("#E6F4F2EE"))
				setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
				setLineSpacing(0f, 1.2f)
			}, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(14) })
		}
		// focusable so the remote's up and down scroll long texts
		val scroll = ScrollView(context).apply {
			addView(list)
			isVerticalScrollBarEnabled = false
			isFocusable = true
			isFocusableInTouchMode = true
		}
		panel.addView(scroll)

		dialog = Dialog(context, android.R.style.Theme_Translucent_NoTitleBar).apply {
			setContentView(panel)
			window?.apply {
				setGravity(Gravity.END)
				setLayout(dp(440), ViewGroup.LayoutParams.MATCH_PARENT)
				addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
				setDimAmount(0.55f)
			}
			setOnDismissListener { dialog = null; onDismiss() }
			show()
		}
		scroll.requestFocus()
	}

	fun dismiss() {
		dialog?.dismiss()
	}
}
