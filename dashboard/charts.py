"""The few chart shapes the dashboard uses, each with its title, units, source, dates and sample.

Series colours were checked with the dataviz palette validator on both page backgrounds. No chart
relies on colour alone: direction is also written in words, and compared periods differ in shape.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

_LIGHT = {"first": "#0b8a6c", "second": "#cc4f14", "muted": "#51625b", "grid": "#dfe7e2", "ink": "#15241e"}
_DARK = {"first": "#2fa98a", "second": "#dd6b2c", "muted": "#a3b8ae", "grid": "#2f463d", "ink": "#ebf2ed"}
_FONT = "'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif"
_ROW_HEIGHT = 30


@dataclass(frozen=True)
class About:
    """What a reader needs before trusting a chart."""

    title: str
    units: str
    source: str
    dates: str
    sample: str


def colours() -> dict[str, str]:
    return _DARK if st.context.theme.type == "dark" else _LIGHT


def _label(text: str, width: int) -> str:
    """Plotly reads some HTML in labels, so names from outside are escaped."""
    short = text if len(text) <= width else text[: width - 1].rstrip() + "…"
    return html.escape(short, quote=False)


def _finish(figure: go.Figure, height: int) -> go.Figure:
    tone = colours()
    grid = tone["grid"]
    figure.update_layout(
        height=height,
        margin={"l": 8, "r": 8, "t": 8, "b": 8},
        showlegend=False,
        dragmode=False,
        bargap=0.42,
        barcornerradius=4,
        font={"family": _FONT, "size": 13, "color": tone["ink"]},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hoverlabel={"namelength": -1},
    )
    # Fixed ranges so that swiping on a phone scrolls the page, not the chart.
    figure.update_xaxes(fixedrange=True, gridcolor=grid, zeroline=False, automargin=True)
    figure.update_yaxes(fixedrange=True, gridcolor=grid, zeroline=False, automargin=True)
    figure.update_xaxes(tickfont={"color": tone["muted"], "size": 12})
    figure.update_yaxes(tickfont={"color": tone["ink"], "size": 13}, ticklabelstandoff=8)
    return figure


def show(
    about: About, figure: go.Figure, table: pd.DataFrame, key: str, column_config: dict | None = None
) -> None:
    """Title, chart, one line saying where the numbers come from, and the same numbers as a table."""
    st.subheader(about.title)
    st.plotly_chart(
        figure, width="stretch", key=key, theme=None, config={"displayModeBar": False}, alt=about.title
    )
    st.caption(
        f"Units: {about.units}. Source: {about.source}. Dates: {about.dates}. Counted: {about.sample}."
    )
    with st.expander("Show these numbers as a table", type="compact"):
        st.dataframe(table, hide_index=True, width="stretch", column_config=column_config)


def bars(names: list[str], values: list[float], texts: list[str]) -> go.Figure:
    """Horizontal bars, largest at the top, each with its number written at the end."""
    high = max([1, *values])
    figure = go.Figure(
        go.Bar(
            x=values,
            y=[_label(name, 34) for name in names],
            orientation="h",
            text=texts,
            textposition="outside",
            cliponaxis=False,
            marker_color=colours()["first"],
            hovertemplate="%{y}: %{text}<extra></extra>",
        )
    )
    figure.update_xaxes(range=[0, high * 1.2], showticklabels=False, showgrid=False)  # room for numbers
    figure.update_yaxes(autorange="reversed", showgrid=False)
    return _finish(figure, _ROW_HEIGHT * len(names) + 30)


def gains_and_losses(names: list[str], values: list[int]) -> go.Figure:
    """Bars either side of zero. Each number sits in the row name, so it can never overlap a bar."""
    tone = colours()
    figure = go.Figure(
        go.Bar(
            x=values,
            y=[_label(f"{name} {value:+,}", 34) for name, value in zip(names, values, strict=True)],
            orientation="h",
            marker_color=[tone["second" if value < 0 else "first"] for value in values],
            hovertemplate="%{y}<extra></extra>",
        )
    )
    figure.update_xaxes(showticklabels=False, showgrid=False, zeroline=True, zerolinecolor=tone["muted"])
    figure.update_yaxes(autorange="reversed", showgrid=False)
    return _finish(figure, _ROW_HEIGHT * len(names) + 30)


def before_and_now(names: list[str], before: list[float], now: list[float], calls: list[str]) -> go.Figure:
    """One row per entity: a hollow circle for the earlier share, a filled diamond for the latest."""
    tone = colours()
    labels = [_label(f"{name}, {call.lower()}", 34) for name, call in zip(names, calls, strict=True)]
    figure = go.Figure()
    for label, old, new, call in zip(labels, before, now, calls, strict=True):
        figure.add_annotation(
            x=max(old, new), y=label, text=f"{new:.1f}%", showarrow=False, xanchor="left", xshift=12
        )
        figure.add_trace(
            go.Scatter(
                x=[old, new],
                y=[label, label],
                mode="lines+markers",
                line={"width": 2, "color": tone["first" if call == "Rising" else "second"]},
                marker={
                    "size": [10, 12],
                    "symbol": ["circle-open", "diamond"],
                    "color": [tone["muted"], tone["first" if call == "Rising" else "second"]],
                    "line": {"width": [2, 0]},
                },
                customdata=["a year before", "latest"],
                hovertemplate="%{y}<br>%{customdata}: %{x:.1f}% of posts<extra></extra>",
            )
        )
    high = max([1, *before, *now])
    figure.update_xaxes(ticksuffix="%", range=[-high * 0.03, high * 1.18])
    figure.update_yaxes(autorange="reversed", showgrid=False)
    return _finish(figure, _ROW_HEIGHT * len(names) + 60)


def line(
    dates: list,
    values: list[float],
    suffix: str = "",
    from_zero: bool = True,
    form: str = ".1f",
    date_form: str = "%b %Y",
) -> go.Figure:
    figure = go.Figure(
        go.Scatter(
            x=dates,
            y=values,
            mode="lines+markers" if len(values) <= 18 else "lines",
            line={"width": 2, "color": colours()["first"]},
            marker={"size": 8},
            hovertemplate=f"%{{x|{date_form}}}: %{{y:{form}}}{suffix}<extra></extra>",
        )
    )
    # The latest value is what people look for, so it is marked and written out.
    figure.add_trace(
        go.Scatter(
            x=dates[-1:],
            y=values[-1:],
            mode="markers+text",
            marker={"size": 9, "color": colours()["first"]},
            text=[f"{value:{form}}{suffix}" for value in values[-1:]],
            textposition="top center",
            cliponaxis=False,
            hoverinfo="skip",
        )
    )
    high = max([1.0, *values])
    figure.update_yaxes(ticksuffix=suffix, rangemode="tozero" if from_zero else "normal")
    if from_zero:
        figure.update_yaxes(range=[0, high * 1.15])
    # Labels sit on real dates: left to itself, a chart of two days gets marked in hours.
    marked = dates[:: -max(1, len(dates) // 4)] if len(dates) > 5 else dates
    figure.update_xaxes(showgrid=False, tickvals=marked, tickformat=date_form)
    figure = _finish(figure, 300)
    figure.update_layout(margin={"l": 8, "r": 30, "t": 16, "b": 8})
    figure.update_yaxes(tickfont={"color": colours()["muted"], "size": 12})
    return figure


def monthly_counts(months: list, counts: list[int]) -> go.Figure:
    figure = go.Figure(
        go.Bar(
            x=months,
            y=counts,
            marker_color=colours()["first"],
            hovertemplate="%{x|%b %Y}: %{y}<extra></extra>",
        )
    )
    figure.update_xaxes(showgrid=False, tickformat="%b<br>%Y", nticks=6)
    figure = _finish(figure, 220)
    figure.update_yaxes(tickfont={"color": colours()["muted"], "size": 12})
    return figure
