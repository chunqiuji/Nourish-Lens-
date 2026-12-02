"""Shared icon-led nutrient views for text and offline, responsive HTML reports."""

from html import escape
from pathlib import Path
from datetime import datetime
import csv
import io
import json

from nutrition import NUTRIENTS, interval, range_text, validate_targets, core_nutrient_keys

STYLE = {
    "energy_kcal": ("⚡", "#E3AB19", "#FFF5D6"),
    "protein_g": ("💪", "#DA6D45", "#FFF0E9"),
    "carbs_total_g": ("🌾", "#B48A31", "#FBF4E4"),
    "carbs_available_g": ("🌾", "#B48A31", "#FBF4E4"),
    "fat_g": ("🥑", "#709D45", "#EFF5E5"),
    "fiber_g": ("🥬", "#229C75", "#E5F7EE"),
    "sodium_mg": ("🧂", "#77839B", "#EFF2F7"),
    "potassium_mg": ("🍌", "#BD983E", "#FCF6E6"),
    "calcium_mg": ("🦴", "#5C8CB6", "#EBF3FB"),
    "iron_mg": ("🔩", "#9C6B65", "#F8EEEC"),
    "zinc_mg": ("🛡️", "#8E7AAF", "#F1EDF8"),
    "vitamin_c_mg": ("🍊", "#D58E28", "#FFF4E3"),
    "vitamin_d_ug": ("☀️", "#C59E31", "#FCF6DE"),
    "vitamin_b12_ug": ("🧬", "#A379A5", "#F6EDF7"),
}
MEAL_LABELS = {
    "breakfast": ("早餐", "Breakfast"), "lunch": ("午餐", "Lunch"),
    "dinner": ("晚餐", "Dinner"), "snack": ("加餐", "Snack"),
    "pending": ("餐次待确认", "Meal type pending"),
}


def text(zh, en, lang):
    return zh if lang == "zh" else en


def nutrient_views(summary, targets=None, lang="zh"):
    targets = validate_targets(targets or {})
    views = []
    for key, (en, cn, unit) in NUTRIENTS.items():
        entry = summary["nutrients"][key]
        if key == "carbs_available_g" and not entry["known_items"] and key not in targets:
            continue
        low, high = interval(entry.get("accounting_total", entry["known_subtotal"]))
        zero_count = entry.get("zero_filled_count", entry["total_items"] - entry["known_items"] + len(summary.get("excluded_items", [])))
        accounting_count = entry.get("accounting_item_count", entry["total_items"] + len(summary.get("excluded_items", [])))
        zero_names = [fill["item"] for fill in entry.get("zero_fills", [])]
        value = range_text(low, high, key) + " " + unit
        goal = targets.get(key)
        reference = text("每日参考量未设置", "Daily reference not set", lang)
        status = text("设置每日参考量后显示比例", "Set a daily reference to show a ratio", lang)
        percent_low = percent_high = None
        kind = goal["kind"] if goal else None
        if goal:
            gl, gh = interval(goal["value"])
            reference = range_text(gl, gh, key) + " " + unit
            if kind == "limit":
                reference = "< " + reference + text(" · 限制参考", " · limit", lang)
            elif kind == "range":
                reference += text(" · 计划范围", " · planned range", lang)
            else:
                reference += text(" · 参考量", " · reference", lang)
            percent_low, percent_high = low / gh * 100, high / gh * 100
            pct = f"{percent_low:.0f}–{percent_high:.0f}%"
            if kind == "limit":
                status = text("限制占比 ", "Limit used ", lang) + pct
                if high >= gh:
                    status += text(" · 可能达到或超过限制", " · may reach/exceed limit", lang)
            elif kind == "range":
                status = (text("低于范围", "Below range", lang) if high < gl else
                          text("高于范围", "Above range", lang) if low > gh else
                          text("与范围重叠", "Overlaps range", lang))
                status += text(" · 相对范围上端 ", " · versus upper bound ", lang) + pct
            else:
                status = text("参考量占比 ", "Reference comparison ", lang) + pct
        if zero_count:
            status += text(f" · 含 0 填充 {zero_count} 项", f" · {zero_count} zero-filled inputs", lang)
        icon, color, tint = STYLE[key]
        views.append({"key": key, "name": cn if lang == "zh" else en, "icon": icon,
                      "color": color, "tint": tint, "value": value, "reference": reference,
                      "status": status, "kind": kind, "percent_low": percent_low,
                      "percent_high": percent_high,
                      "coverage": f"{accounting_count}/{accounting_count}",
                      "missing_items": [], "zero_filled_count": zero_count,
                      "zero_filled_items": list(dict.fromkeys(zero_names)),
                      "accounting_complete": True,
                      "food_contributions": entry.get("food_contributions", []),
                      "complete": entry["complete"]})
    return views


def dashboard_views(summary, targets=None, lang="zh"):
    """Six visible nutrient groups; carbohydrate definitions are never summed."""
    views = {view["key"]: view for view in nutrient_views(summary, targets, lang)}
    keys = core_nutrient_keys(summary, targets)
    carb = keys[2]
    result = [views[key] for key in keys]
    for view in result:
        if view["key"] == carb:
            view["name"] = text("碳水化合物", "Carbohydrate", lang)
            view["reference"] += text(" · 总碳水口径", " · total carbohydrate basis", lang) if carb == "carbs_total_g" else text(" · 可利用碳水口径", " · available carbohydrate basis", lang)
    return result


def text_bar(view):
    if view["percent_low"] is None:
        return "░" * 16
    low = max(0, min(16, int(view["percent_low"] / 100 * 16)))
    high = max(low, min(16, int(view["percent_high"] / 100 * 16)))
    return "█" * low + "▒" * (high - low) + "░" * (16 - high)


def meal_line(summary, lang):
    slots = summary.get("main_meals", {})
    bits = []
    for key in ("breakfast", "lunch", "dinner"):
        label = MEAL_LABELS[key][0 if lang == "zh" else 1]
        status = text("已记录", "Logged", lang) if slots.get(key) else text("未记录", "Not logged", lang)
        bits.append(label + " · " + status)
    bits.append(text("加餐 ", "Snacks ", lang) + str(summary.get("snack_count", 0)))
    if summary.get("pending_count"):
        bits.append(text("待确认 ", "Pending ", lang) + str(summary["pending_count"]))
    return bits


def source_lines(targets, visible_keys=None):
    return [f"{key}: {goal['source']}; {goal['population']}; {goal['reference_type']}; reviewed {goal['review_date']}"
            for key, goal in (targets or {}).items() if visible_keys is None or key in visible_keys]


def contribution_text(view, lang):
    unit = NUTRIENTS[view["key"]][2]
    foods = [(text("烹调油", "Cooking oil", lang) if item["name"] == "烹调油 / Cooking oil" else item["name"]) + " " + range_text(item["low"], item["high"], view["key"]) + " " + unit
             for item in view["food_contributions"]]
    return text("食物贡献汇总：", "Food contributions: ", lang) + (
        "；".join(foods) if foods else text("暂无已计入的非零来源", "No nonzero contributions recorded", lang))


def render_markdown(summary, targets=None, lang="zh", title=""):
    views = dashboard_views(summary, targets, lang)
    lines = [f"# {title or text('今日营养进度', 'Daily nourishment', lang)}", ""]
    if summary.get("demo"):
        lines += ["**DEMO / 合成演示数据，非个人建议。**", ""]
    if "main_meals" in summary:
        lines += ["　｜　".join(meal_line(summary, lang)), ""]
    if summary.get("excluded_items"):
        lines += [text("按 0 记账项目：", "Zero-accounting items: ", lang) + "、".join(x["name"] for x in summary["excluded_items"]), ""]
    estimates = [item["name"] + ": " + item["estimate_basis"] for meal in summary.get("events", []) for item in meal.get("items", []) if item.get("estimate_basis")]
    if estimates:
        lines += [text("估算依据：", "Estimate basis: ", lang) + " · ".join(estimates), ""]
    for view in views:
        lines += [f"**{view['icon']} {view['name']}**　{view['value']}",
                  f"`{text_bar(view)}`　{view['status']}",
                  f"{view['reference']} · {text('记账项', 'Accounted inputs', lang)} {view['coverage']}",
                  contribution_text(view, lang), ""]
        if view["zero_filled_items"]:
            lines += [text("0 填充：", "Zero-filled: ", lang) + "、".join(view["zero_filled_items"]), ""]
    lines += [text("实色：估算低端；浅色：份量区间。普通食物可按常规份量估算；0 记账原因见明细。",
                   "Solid: lower estimate; lighter: portion range. Ordinary foods may use conventional portions; see details for zero-accounting reasons.", lang), ""]
    sources = source_lines(targets, {view["key"] for view in views})
    if sources:
        lines += [text("参考来源：", "Reference sources:", lang), ""] + ["- " + s for s in sources]
    return "\n".join(lines) + "\n"


def render_html(summary, targets=None, lang="zh", title=""):
    views = dashboard_views(summary, targets, lang)
    heading = title or text("今日营养进度", "Daily nourishment", lang)
    pieces = []
    for view in views:
        low, high = view["percent_low"], view["percent_high"]
        if low is None:
            track = '<div class="track unknown" aria-hidden="true"></div>'
        else:
            a, b = min(100, max(0, low)), min(100, max(0, high))
            # aria-valuetext communicates the interval, never a fabricated midpoint.
            aria = escape(view["name"] + ": " + view["value"] + "; " + view["status"], quote=True)
            track = (f'<div class="track" role="img" aria-label="{aria}">'
                     f'<span class="upper" style="width:{b:.3f}%"></span>'
                     f'<span class="lower" style="width:{a:.3f}%"></span></div>')
        reason = ""
        if view["zero_filled_items"]:
            label = text("查看 0 填充明细", "View zero-filled inputs", lang)
            reason = f'<details class="data-reason"><summary>{label}</summary><p>{escape("、".join(view["zero_filled_items"]))}</p></details>'
        pieces.append(f'''<article class="nutrient" style="--accent:{view['color']};--tint:{view['tint']}">
<div class="symbol" aria-hidden="true">{view['icon']}</div><div class="nutrient-body">
<div class="row-head"><h2>{escape(view['name'])}</h2><strong>{escape(view['value'])}</strong></div>
{track}<div class="row-foot"><span>{escape(view['reference'])}</span><span>{escape(view['status'])}</span></div>
<p class="food-contributions">{escape(contribution_text(view, lang))}</p>
<p class="coverage">{text('记账项', 'Accounted inputs', lang)} {view['coverage']}</p>{reason}</div></article>''')
    chips = "".join(f'<span class="meal-chip">{escape(label)}</span>' for label in meal_line(summary, lang))
    events = []
    for meal in summary.get("events", []):
        category = MEAL_LABELS.get(meal.get("meal_type", "pending"), MEAL_LABELS["pending"])[0 if lang == "zh" else 1]
        time = meal.get("eaten_at")
        clock = datetime.fromisoformat(time).strftime("%H:%M:%S") if time else None
        label = f"{clock} · {category}" if clock else category
        if meal.get("time_source") == "clock_read_assumed_eating_time":
            label += text("（按记录时间推定）", " (from record time)", lang)
        names = " · ".join(item["name"] for item in meal.get("items", []))
        estimates = [item["name"] + ": " + item["estimate_basis"] for item in meal.get("items", []) if item.get("estimate_basis")]
        basis = '<p>' + escape(text("估算依据：", "Estimate basis: ", lang) + " · ".join(estimates)) + '</p>' if estimates else ''
        events.append(f'<li><span>{escape(label)}</span><p>{escape(names)}</p>{basis}</li>')
    sources = "".join("<li>" + escape(line) + "</li>" for line in source_lines(targets, {view["key"] for view in views}))
    banner = '<div class="demo">DEMO · 合成演示数据 / Synthetic example</div>' if summary.get("demo") else ""
    if summary.get("excluded_items"):
        scope = text("按 0 记账项目：", "Zero-accounting items: ", lang) + "、".join(x["name"] for x in summary["excluded_items"])
        banner += '<p class="scope-note">' + escape(scope) + '</p>'
    template = (Path(__file__).resolve().parents[1] / "assets" / "dashboard.html").read_text(encoding="utf-8")
    tokens = {"LANG": "zh-CN" if lang == "zh" else "en", "TITLE": escape(heading),
              "BANNER": banner, "CHIPS": chips, "NUTRIENTS": "".join(pieces),
              "EYEBROW": "NOURISH LENS / DAILY JOURNAL",
              "SUBTITLE": text("把每一餐，慢慢累积成好习惯。", "Small meals. A nourishing daily picture.", lang),
              "LEGEND": text("实色：估算低端　浅色：估算区间。普通食物可按常规份量估算；0 记账原因见明细。", "Solid: lower estimate · Light: estimate range. Ordinary foods may use conventional portions; see details for zero-accounting reasons.", lang),
              "EVENT_TITLE": text("今天吃了什么", "Today's food journal", lang),
              "EVENTS": "".join(events) or '<li>' + text("还没有食物记录", "No food logged yet", lang) + '</li>',
              "SOURCES_LABEL": text("查看参考依据", "Reference details", lang), "SOURCES": sources,
              "FOOTNOTE": text("营养记账值 · 份量区间不是统计置信区间 · 本地离线报告", "Nutrient accounting values · Ranges are not statistical confidence intervals · Local offline report", lang)}
    if summary.get("report_clock"):
        clock = summary["report_clock"]
        tokens["FOOTNOTE"] += " · " + text("更新于 ", "Updated ", lang) + escape(clock["local"] + " · " + clock["timezone"])
    # One-pass substitution: data containing a template-like token remains data.
    import re
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: tokens[match.group(1)], template)


def weekly_value(value, key, lang):
    if value is None:
        return text("暂无记录", "No logged data", lang)
    return range_text(value["low"], value["high"], key) + " " + NUTRIENTS[key][2]


def weekly_observations(entry, lang):
    lines = []
    for observation in entry["observations"]:
        direction = {
            "recorded_below_reference": text("已记录部分低于当前参考范围", "Recorded intake below current reference", lang),
            "recorded_above_reference": text("已记录部分高于当前参考范围", "Recorded intake above current reference", lang),
            "at_or_above_limit": text("已记录部分达到或超过当前限制", "Recorded intake at or above current limit", lang),
        }[observation["comparison"]]
        lines.append(f"{observation['start_date']}–{observation['end_date']} · " +
                     text(f"连续 {observation['consecutive_days']} 个日历日：", f"{observation['consecutive_days']} consecutive calendar days: ", lang) + direction)
    return lines


def weekly_notes(lang):
    return text(
        "均值仅计算有记录日期的已记录摄入，空白日期不按0计入；原始缺失与0填充分别标示。全天记录完整性尚未确认，不能据此判断营养缺乏或过量。连续观察至少3个日历日，空白日打断；0填充或缺失不能支持连续偏低。比较采用当前保存的参考量，不重建历史计划。",
        "Means use recorded intake on logged dates only; unlogged dates are not zeros. Raw missing data and zero fills are distinguished. Whole-day logging completeness is unconfirmed; these observations do not diagnose deficiency or excess. Runs require at least 3 calendar days and break on gaps; missing data/zero fills cannot support a below-reference run. Comparisons use current saved references, not reconstructed historical plans.", lang)


def render_weekly_markdown(summary, targets=None, lang="zh"):
    title = text("滚动营养趋势", "Rolling nutrition trends", lang)
    lines = [f"# {summary['start_date']} — {summary['end_date']} · {title}", "",
             text("有记录天数：", "Logged days: ", lang) + f"{summary['logged_days']} / {summary['total_days']}", "",
             weekly_notes(lang), ""]
    if summary.get("demo"):
        lines += ["DEMO · 合成演示数据 / Synthetic example", ""]
    for key, entry in summary["nutrients"].items():
        name = NUTRIENTS[key][1 if lang == "zh" else 0]
        lines += [f"**{STYLE[key][0]} {name}**", "",
                  text("有记录日记账均值：", "Accounting mean per logged day: ", lang) + weekly_value(entry["mean"], key, lang),
                  text("最低日值：", "Minimum daily value: ", lang) + weekly_value(entry["minimum"], key, lang) + " · " +
                  text("最高日值：", "Maximum daily value: ", lang) + weekly_value(entry["maximum"], key, lang),
                  text(f"无0填充且原始成分齐全 {entry['unfilled_data_days']} 天；原始成分缺失 {entry['raw_missing_days']} 天；含0填充 {entry['zero_filled_days']} 天。",
                       f"Complete composition without fills: {entry['unfilled_data_days']} days; raw component gaps: {entry['raw_missing_days']} days; zero-filled: {entry['zero_filled_days']} days.", lang)]
        lines.extend(weekly_observations(entry, lang))
        lines.append("")
    lines += [text("最低/最高对各日日区间的两端分别取极值，端点可能来自不同日期；不取中点进行排名。",
                   "Min/max take the extrema of daily interval endpoints separately; endpoints can come from different dates. No midpoint ranking is used.", lang), ""]
    if summary["unlogged_dates"]:
        lines += [text("无记录日期：", "Unlogged dates: ", lang) + ", ".join(summary["unlogged_dates"]), ""]
    sources = source_lines(targets, set(summary["nutrients"]))
    if sources:
        lines += [text("当前参考依据：", "Current reference details: ", lang), ""] + ["- " + line for line in sources]
    return "\n".join(lines) + "\n"


def render_weekly_html(summary, targets=None, lang="zh"):
    cards = []
    for key, entry in summary["nutrients"].items():
        icon, color, tint = STYLE[key]
        name = NUTRIENTS[key][1 if lang == "zh" else 0]
        observations = weekly_observations(entry, lang)
        quality = text(f"原始成分缺失 {entry['raw_missing_days']} 天 · 含0填充 {entry['zero_filled_days']} 天 · 无填充且成分齐全 {entry['unfilled_data_days']} 天",
                       f"Raw gaps: {entry['raw_missing_days']} days · Zero fills: {entry['zero_filled_days']} days · Complete without fills: {entry['unfilled_data_days']} days", lang)
        extrema = text("最低日值：", "Minimum daily: ", lang) + weekly_value(entry["minimum"], key, lang) + " · " + text("最高日值：", "Maximum daily: ", lang) + weekly_value(entry["maximum"], key, lang)
        observation_html = "".join('<p class="food-contributions">' + escape(line) + '</p>' for line in observations)
        cards.append(f'<article class="nutrient" style="--accent:{color};--tint:{tint}"><div class="symbol" aria-hidden="true">{icon}</div><div class="nutrient-body"><div class="row-head"><h2>{escape(name)}</h2><strong>{escape(weekly_value(entry["mean"], key, lang))}</strong></div><p class="food-contributions">{escape(extrema)}</p><p class="coverage">{escape(quality)}</p>{observation_html}</div></article>')
    events = "".join('<li><span>' + day["date"] + '</span><p>' + escape(
        text(f"已记录 {day['meal_count']} 次摄入；全天完整性未确认", f"{day['meal_count']} intakes logged; whole-day completeness unconfirmed", lang)
        if day["logged"] else text("无记录，跳过均值计算", "Unlogged; excluded from means", lang)) + '</p></li>' for day in summary["days"])
    tokens = {
        "LANG": "zh-CN" if lang == "zh" else "en",
        "TITLE": escape(summary["start_date"] + " — " + summary["end_date"] + " · " + text("滚动营养趋势", "Rolling nutrition trends", lang)),
        "BANNER": ('<div class="demo">DEMO · Synthetic example / 合成演示</div>' if summary.get("demo") else '') + '<p class="scope-note">' + escape(weekly_notes(lang)) + '</p>',
        "CHIPS": '<span class="meal-chip">' + text("有记录天数 ", "Logged days ", lang) + f"{summary['logged_days']} / {summary['total_days']}</span>",
        "NUTRIENTS": "".join(cards), "EYEBROW": "NOURISH LENS / ROLLING TRENDS",
        "SUBTITLE": text("有记录日期的记账均值；结合数据覆盖，关注多日习惯。", "Accounting means on logged dates; consider coverage and patterns over time.", lang),
        "LEGEND": text("最低/最高分别对每日估算区间两端取极值，端点可能来自不同日期。", "Min/max use daily interval endpoints separately; endpoints may come from different dates.", lang),
        "EVENT_TITLE": text("每日记录覆盖", "Daily logging coverage", lang), "EVENTS": events,
        "SOURCES_LABEL": text("查看当前参考依据", "Current reference details", lang),
        "SOURCES": "".join("<li>" + escape(line) + "</li>" for line in source_lines(targets, set(summary["nutrients"]))),
        "FOOTNOTE": text("本地滚动统计 · 已记录摄入观察，不是诊断", "Local rolling statistics · Recorded-intake observations, not diagnoses", lang),
    }
    import re
    template = (Path(__file__).resolve().parents[1] / "assets" / "dashboard.html").read_text(encoding="utf-8")
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: tokens[match.group(1)], template)


CSV_FIELDS = ("record_type", "date", "meal_id", "meal_type", "eaten_at", "meal_count", "food_names",
              "nutrient", "unit", "known_subtotal_low", "known_subtotal_high", "accounting_total_low",
              "accounting_total_high", "raw_component_complete", "nutrient_data_complete", "known_items",
              "total_items", "zero_filled_count", "missing_items", "zero_fills", "day_logging_confirmed",
              "logging_scope", "assumptions")


def render_csv(records):
    """Long format: one nutrient per meal/day row; CSV quoting preserves free text."""
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for record in records:
        for view in dashboard_views(record["summary"]):
            key = view["key"]
            entry = record["summary"]["nutrients"][key]
            row = {field: record[field] for field in ("record_type", "date", "meal_id", "meal_type", "eaten_at", "meal_count")}
            row.update(food_names="；".join(record["food_names"]), nutrient=key, unit=NUTRIENTS[key][2],
                       known_subtotal_low=entry["known_subtotal"]["low"], known_subtotal_high=entry["known_subtotal"]["high"],
                       accounting_total_low=entry["accounting_total"]["low"], accounting_total_high=entry["accounting_total"]["high"],
                       raw_component_complete=str(entry["complete"]).lower(),
                       nutrient_data_complete=str(entry["complete"] and not entry["zero_filled_count"]).lower(),
                       known_items=entry["known_items"], total_items=entry["total_items"],
                       zero_filled_count=entry["zero_filled_count"],
                       missing_items=json.dumps(entry["missing_items"], ensure_ascii=False),
                       zero_fills=json.dumps(entry["zero_fills"], ensure_ascii=False),
                       day_logging_confirmed="false", logging_scope="recorded_so_far",
                       assumptions=json.dumps(record["assumptions"], ensure_ascii=False))
            # Preserve text while preventing spreadsheet formula execution on open.
            row = {key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value
                   for key, value in row.items()}
            writer.writerow(row)
    return stream.getvalue()
