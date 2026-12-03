package org.jellyfin.androidtv.ui.presentation

import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.util.TypedValue
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.view.isVisible
import androidx.leanback.widget.HeaderItem
import androidx.leanback.widget.Presenter
import androidx.leanback.widget.Row
import androidx.leanback.widget.RowHeaderPresenter
import org.jellyfin.androidtv.ui.everflix.DiscoverReload

/**
 * A row header that can also open a section: its name in big letters with a quiet «Recargar» pill beside it,
 * a thin line under them, then the row's own title.
 */
class SectionHeaderItem(name: String, val section: String) : HeaderItem(name)

class CustomRowHeaderPresenter : RowHeaderPresenter() {
	override fun onSelectLevelChanged(holder: ViewHolder) = Unit

	override fun onCreateViewHolder(parent: ViewGroup): Presenter.ViewHolder {
		val ctx = parent.context
		fun px(dp: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, dp, ctx.resources.displayMetrics).toInt()
		val box = LinearLayout(ctx).apply {
			orientation = LinearLayout.VERTICAL
			layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
		}
		val top = LinearLayout(ctx).apply {
			tag = "sectionBar"
			orientation = LinearLayout.HORIZONTAL
			gravity = Gravity.CENTER_VERTICAL
			setPadding(0, px(18f), 0, px(6f))
		}
		val section = TextView(ctx).apply {
			tag = "section"
			setTextColor(0xFFF4F2EE.toInt())
			setTextSize(TypedValue.COMPLEX_UNIT_SP, 26f)
			typeface = Typeface.DEFAULT_BOLD
		}
		val reload = TextView(ctx).apply {
			tag = "reload"
			setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
			typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
			setPadding(px(14f), px(4f), px(14f), px(4f))
			layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginStart = px(16f) }
		}
		top.addView(section)
		top.addView(reload)
		paintReload(reload)
		val line = View(ctx).apply {
			tag = "line"
			setBackgroundColor(0x66F4F2EE)
			layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, px(1f)).apply { bottomMargin = px(12f) }
		}
		box.addView(top)
		box.addView(line)
		box.addView(LayoutInflater.from(ctx).inflate(androidx.leanback.R.layout.lb_row_header, box, false))
		top.isVisible = false
		line.isVisible = false
		return ViewHolder(box)
	}

	override fun onBindViewHolder(viewHolder: Presenter.ViewHolder, item: Any?) {
		super.onBindViewHolder(viewHolder, item)
		val header = (item as? Row)?.headerItem as? SectionHeaderItem
		val section = viewHolder.view.findViewWithTag<TextView>("section") ?: return
		val line = viewHolder.view.findViewWithTag<View>("line")
		section.text = header?.section.orEmpty()
		viewHolder.view.findViewWithTag<View>("sectionBar")?.isVisible = header != null
		line?.isVisible = header != null
		viewHolder.view.findViewWithTag<TextView>("reload")?.let(::paintReload)
	}

	companion object {
		/** Discreet: a thin grey outline; filled white only while the remote is on it. */
		fun paintReload(view: TextView) {
			val armed = DiscoverReload.armed.value
			val density = view.resources.displayMetrics.density
			view.text = if (DiscoverReload.loading.value) "Recargando…" else "↻ Recargar"
			view.setTextColor(if (armed) 0xFF0B0D12.toInt() else 0xB3F4F2EE.toInt())
			view.background = GradientDrawable().apply {
				cornerRadius = 999f
				if (armed) setColor(0xFFF4F2EE.toInt()) else setStroke((1 * density).toInt().coerceAtLeast(1), 0x4DF4F2EE)
			}
		}
	}
}
