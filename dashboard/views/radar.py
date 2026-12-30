"""Radar: which roles and skills are rising or fading, one source at a time."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from career_buddy import fields
from career_buddy.coach import match
from career_buddy.radar import forecast
from career_buddy.radar import trends as radar
from career_buddy.reports import common
from career_buddy.sources import hackernews, hiring_lab
from dashboard import charts, data, ui

CHART_ROWS = 10
CALLS = {radar.RISING: "▲ Rising", radar.FADING: "▼ Fading", radar.STEADY: "■ Steady"}
KINDS = {"Skills": "skill", "Roles": "role"}
RULE = (
    f"A call needs at least {radar.MIN_MENTIONS} mentions, a change in share of 20% or more and a corrected "
    f"p below {radar.MAX_CORRECTED_P:.2f} (two-proportion test with a Benjamini-Hochberg correction)."
)


def name_of(trend: radar.Trend) -> str:
    return match.skill_name(trend.entity) if trend.entity_type == "skill" else match.role_name(trend.entity)


def verdict() -> None:
    """Said before any chart, because it decides how much weight the charts deserve."""
    result = data.backtest()
    if not result or not result.get("decisions"):
        ui.empty(
            f"{common.NOT_ENOUGH} to say whether the radar predicts anything: the backtest on Hacker News "
            "history has no scored call yet.",
            "backtest",
        )
        return
    with st.container(key="card_verdict"):
        st.subheader("Does the radar predict anything?")
        st.markdown(f"**Tested on past data, the radar {ui.esc(result['verdict'])}.**")
        st.markdown(
            f"It was right in {result['hit_rate']:.0%} of {result['decisions']} calls on "
            f"{result['distinct_entities']} roles and skills, {ui.months(result['first_month'])} to "
            f"{ui.months(result['last_month'])}. Its error score (Brier) is {result['brier_rule']:.3f} against "
            f"{result['brier_baseline']:.3f} for the best guess that uses no skill. Lower is better."
        )
        with st.expander("How this was tested", type="compact"):
            st.markdown(ui.esc(result.get("method")))


def growth_forecast() -> None:
    """The trained model's test. Its forecasts appear only for a source where it passed."""
    result = data.growth_forecast()
    if not result:
        ui.empty(f"{common.NOT_ENOUGH}: the growth model has not been trained yet.", "forecast")
        return
    with st.container(key="card_forecast"):
        st.subheader("Can a trained model predict growth?")
        for line in forecast.summary(result):
            st.markdown(ui.esc(line))
        items = forecast.shown(result)
        if items:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Name": [_forecast_name(item) for _, item in items],
                        "Chance %": [round(100 * item["probability"]) for _, item in items],
                        "Usual chance %": [round(100 * item["usual"]) for _, item in items],
                        "Known by": [item["outcome_by"] for _, item in items],
                        "Source": [source for source, _ in items],
                    }
                ),
                hide_index=True,
                width="stretch",
            )
        with st.expander("How the model was tested", type="compact"):
            st.markdown(ui.esc(result["method"]))


def _forecast_name(item: dict) -> str:
    names = {"skill": match.skill_name, "role": match.role_name}
    return names.get(item["entity_type"], str)(item["entity"])


def trend_table(found: list[radar.Trend]) -> pd.DataFrame:
    def percent(value: float | None) -> float | None:
        return None if value is None else round(100 * value, 1)

    return pd.DataFrame(
        {
            "Name": [name_of(t) for t in found],
            "Call": [CALLS[t.call] for t in found],
            "Now %": [percent(t.share) for t in found],
            "Before %": [percent(t.share_before) for t in found],
            "Change %": [percent(t.change) for t in found],
            "Posts now": [f"{t.mentions} of {t.posts}" for t in found],
            "Posts before": [f"{t.mentions_before} of {t.posts_before}" for t in found],
            "Corrected p": [None if t.p_corrected is None else round(t.p_corrected, 3) for t in found],
        }
    )


def ranked_table(found: list[radar.Trend]) -> None:
    tested = [t for t in found if t.call != radar.TOO_LITTLE]
    st.subheader("Every role or skill with enough mentions")
    st.dataframe(
        trend_table(tested),
        hide_index=True,
        width="stretch",
        column_config={
            "Name": st.column_config.TextColumn(pinned=True),
            "Corrected p": st.column_config.NumberColumn(format="%.3f"),
            "Now %": st.column_config.ProgressColumn(
                format="%.1f%%", min_value=0, max_value=max([1.0, *(100 * (t.share or 0) for t in tested)])
            ),
        },
    )
    skipped = len(found) - len(tested)
    st.caption(
        f"{len(tested)} with enough mentions; {skipped} more have too little data "
        f"(under {radar.MIN_MENTIONS} mentions). {RULE}"
    )


def movers_chart(found: list[radar.Trend], source: str) -> None:
    moved = [t for t in found if t.call in (radar.RISING, radar.FADING) and t.share_before is not None]
    if not moved:
        ui.empty(
            "No role or skill is called rising or fading in this comparison.", f"movers_{found[0].source}"
        )
        return
    moved.sort(key=lambda t: abs(t.share - t.share_before), reverse=True)
    top = moved[:CHART_ROWS]
    about = charts.About(
        title="Biggest moves",
        units="percent of posts that mention it; hollow circle is before, filled diamond is latest",
        source=source,
        dates=ui.months(f"{top[0].period} against {top[0].compared_with}"),
        sample=f"{top[0].posts:,} latest and {top[0].posts_before:,} earlier posts; {len(top)} of "
        f"{len(moved)} rising or fading shown",
    )
    figure = charts.before_and_now(
        [name_of(t) for t in top],
        [100 * t.share_before for t in top],
        [100 * t.share for t in top],
        [t.call for t in top],
    )
    charts.show(about, figure, trend_table(top), f"movers_{top[0].source}_{top[0].entity_type}")


def history_chart(key: data.Stamp, found: list[radar.Trend], kind: str) -> None:
    named = {t.entity: name_of(t) for t in found if t.call != radar.TOO_LITTLE}
    if not named:
        return
    entity = st.selectbox("Month by month for", list(named), format_func=named.get, key=f"history_{kind}")
    points = data.monthly_share(key, kind, entity)
    months = [month for month, _, _ in points]
    shares = [100 * mentions / posts for _, mentions, posts in points]
    about = charts.About(
        title=f"{named[entity]}, month by month",
        units="percent of posts in the month",
        source="Hacker News 'Who is hiring?' threads",
        dates=f"{months[0]:%b %Y} to {months[-1]:%b %Y}",
        sample=f"{sum(p for _, _, p in points):,} posts in {len(points)} months",
    )
    table = pd.DataFrame(
        {
            "Month": [f"{m:%b %Y}" for m in months],
            "Share %": [round(share, 1) for share in shares],
            "Posts mentioning": [mentions for _, mentions, _ in points],
            "All posts": [posts for _, _, posts in points],
        }
    )
    charts.show(about, charts.line(months, shares, "%"), table, f"monthly_{kind}")


def bias(note: str) -> None:
    st.caption(f"**Bias of this source.** {note}")


def hackernews_panel(key: data.Stamp) -> None:
    bias(hackernews.BIAS_NOTE)
    choice = st.segmented_control("Compare", list(KINDS), default="Skills", required=True, key="hn_kind")
    kind = KINDS[choice]
    found = data.hackernews_trends(key, kind)
    if not any(t.call != radar.TOO_LITTLE for t in found):
        note = next((t.note for t in found if t.note), "No role or skill has enough mentions.")
        ui.empty(f"{common.NOT_ENOUGH}. {ui.esc(note)}", "hackernews")
        return
    st.markdown(
        ui.months(
            f"{found[0].period} compared with the same months a year earlier, {found[0].compared_with}."
        )
    )
    left, right = st.columns(2, gap="large")
    with left:
        movers_chart(found, "Hacker News 'Who is hiring?' threads")
    with right:
        history_chart(key, found, kind)
    ranked_table(found)


def boards_panel(key: data.Stamp) -> None:
    bias(
        "Only the companies on the watchlist that have a public job board, so it is not the whole market. "
        "Only new postings are counted."
    )
    choice = st.segmented_control("Compare", list(KINDS), default="Skills", required=True, key="board_kind")
    board = data.board_radar(key, KINDS[choice])
    if board.status != "ok":
        ui.empty(ui.esc(board.message), "boards")
        return
    st.markdown(ui.esc(board.message))
    movers_chart(board.trends, "public company job boards")
    ranked_table(board.trends)


def indeed_panel(key: data.Stamp) -> None:
    bias(hiring_lab.BIAS_NOTE)
    summaries = data.market_series(key)
    if not summaries:
        ui.empty(f"{common.NOT_ENOUGH}: no published series is stored yet.", "indeed")
        return
    names = {(s.source, s.country, s.series): f"{s.series} ({s.country})" for s in summaries}
    options = sorted(names, key=names.get)
    wanted = [o for o in options if o[1] == "US" and o[2].startswith("Software Development, total")]
    chosen = st.selectbox(
        "Series", options, index=options.index(wanted[0]) if wanted else 0, format_func=names.get
    )
    summary = next(s for s in summaries if (s.source, s.country, s.series) == chosen)
    points = data.series_points(key, *chosen)
    days = [day for day, _ in points]
    values = [value for _, value in points]
    about = charts.About(
        title=names[chosen],
        units=summary.unit or "not stated",
        source=hiring_lab.CREDIT,
        dates=f"{common.day(days[0])} to {common.day(days[-1])}",
        sample=f"{len(points):,} published points; Indeed does not publish how many postings are behind them",
    )
    before = (
        f" It was {summary.year_ago:g} on {common.day(summary.year_ago_date)}."
        if summary.year_ago is not None
        else ""
    )
    st.markdown(f"Latest value {summary.latest:g} on {common.day(summary.latest_date)}.{before}")
    table = pd.DataFrame({"Date": days, "Value": values})
    suffix = "%" if (summary.unit or "").startswith("%") else ""
    charts.show(about, charts.line(days, values, suffix, from_zero=bool(suffix)), table, "indeed_series")


def fresher_section(key: data.Stamp) -> None:
    st.subheader("How open each role is to freshers")
    if key.public:
        ui.empty("This depends on a personal profile, so it is not shown in the public view.", "openness")
        return
    found = data.openness(key)
    if not found:
        ui.empty(f"{common.NOT_ENOUGH}: no open posting has been sorted into a role yet.", "openness")
        return
    st.markdown(
        "Share of open company-board postings in each role that you can apply to now or later. A role can "
        "be rising and still closed to beginners. No source says how many people apply."
    )
    table = pd.DataFrame(
        {
            "Role": [match.role_name(o.role) for o in found],
            "Now or later %": [round(100 * o.share, 1) for o in found],
            "Open postings": [o.open_postings for o in found],
            "Now": [o.eligible_now for o in found],
            "Later": [o.eligible_later for o in found],
            "Not stated": [o.unclear for o in found],
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        height=390,
        column_config={
            "Now or later %": st.column_config.ProgressColumn(
                format="%.1f%%", min_value=0, max_value=max([1.0, *(100 * o.share for o in found)])
            ),
        },
    )


def predictions_section(key: data.Stamp) -> None:
    st.subheader("Predictions")
    found = data.predictions(key)
    if not found:
        ui.empty(
            "No prediction is logged yet. Each Rising or Fading call is written down and checked 90 days later.",
            "predictions",
        )
        return
    done = [p for p in found if p["outcome"] != "pending"]
    pending = [p for p in found if p["outcome"] == "pending"]
    if done:
        right = sum(p["outcome"] == "correct" for p in done)
        st.markdown(f"{right} of {len(done)} resolved predictions were correct.")
    if pending:
        st.markdown(
            f"{len(pending)} are waiting. The next falls due on {common.day(pending[0]['resolves_on'])}."
        )
    st.dataframe(
        pd.DataFrame(
            {
                "About": [
                    match.skill_name(p["entity"])
                    if p["entity_type"] == "skill"
                    else match.role_name(p["entity"])
                    for p in found
                ],
                "Chance": [100 * p["probability"] for p in found],
                "Due": [p["resolves_on"] for p in found],
                "Outcome": [p["outcome"] for p in found],
                "Claim": [ui.months(p["claim"]) for p in found],
                "Made": [p["made_on"] for p in found],
            }
        ),
        hide_index=True,
        width="stretch",
        height=390,
        column_config={
            "Chance": st.column_config.ProgressColumn(format="%.0f%%", min_value=0, max_value=100),
        },
    )


def render() -> None:
    key = data.stamp()
    ui.header(
        "Radar",
        "Shares of postings, never raw counts. Each source is shown on its own, because each is biased in "
        "its own way.",
    )
    if "Hacker News" in fields.about()["left_out"]:
        st.subheader("Company boards")
        boards_panel(key)
        st.caption(
            "The other two sources of this page, Hacker News and Indeed Hiring Lab, are read for software jobs only."
        )
    else:
        verdict()
        growth_forecast()
        first, second, third = st.tabs(["Hacker News", "Company boards", "Indeed Hiring Lab"])
        with first:
            hackernews_panel(key)
        with second:
            boards_panel(key)
        with third:
            indeed_panel(key)
    left, right = st.columns(2, gap="large")
    with left:
        fresher_section(key)
    with right:
        predictions_section(key)


render()
