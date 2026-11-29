package org.jellyfin.androidtv.ui.presentation

import android.graphics.Typeface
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

/** A row header that can also open a section: its name in big letters and a thin line under it, then the row's own title. */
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
		val section = TextView(ctx).apply {
			tag = "section"
			setTextColor(0xFFF4F2EE.toInt())
			setTextSize(TypedValue.COMPLEX_UNIT_SP, 26f)
			typeface = Typeface.DEFAULT_BOLD
			setPadding(0, px(18f), 0, px(6f))
		}
		val line = View(ctx).apply {
			tag = "line"
			setBackgroundColor(0x66F4F2EE)
			layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, px(1f)).apply { bottomMargin = px(12f) }
		}
		box.addView(section)
		box.addView(line)
		box.addView(LayoutInflater.from(ctx).inflate(androidx.leanback.R.layout.lb_row_header, box, false))
		section.isVisible = false
		line.isVisible = false
		return ViewHolder(box)
	}

	override fun onBindViewHolder(viewHolder: Presenter.ViewHolder, item: Any?) {
		super.onBindViewHolder(viewHolder, item)
		val header = (item as? Row)?.headerItem as? SectionHeaderItem
		val section = viewHolder.view.findViewWithTag<TextView>("section") ?: return
		val line = viewHolder.view.findViewWithTag<View>("line")
		section.text = header?.section.orEmpty()
		section.isVisible = header != null
		line?.isVisible = header != null
	}
}
