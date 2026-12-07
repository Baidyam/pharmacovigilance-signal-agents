"""Look of the app: warm neutral surfaces, serif headings, soft cards, one clay accent.

HTML builders return strings for st.html; every value from data is escaped.
"""

from __future__ import annotations

from html import escape
from typing import Any

# Surfaces, text and accent
INK, INK_2, MUTED = "#1f1e1d", "#5e5d59", "#8a8880"
BG, SURFACE, SURFACE_2, BORDER = "#faf9f5", "#ffffff", "#f3f1ea", "#e6e3d9"
ACCENT, ACCENT_SOFT = "#c96442", "#f6e7df"

# Verdict colours: status-like, each shown with an icon and a label, never colour alone
VERDICT = {
    "red": ("#b3432b", "#fbe9e4", "●"),
    "orange": ("#a8660b", "#fcf0dc", "▲"),
    "green": ("#3c7a4a", "#e6f2e8", "✓"),
    "blue": ("#35619a", "#e5edf8", "?"),
    "gray": (INK_2, SURFACE_2, "–"),
}

# Chart series: the first three categorical slots of the reference palette (validated all-pairs, light mode)
SERIES = {"Single agent": "#257de0", "Multi-agent": "#f47230", "Multi-agent + critic": "#00b894"}

CSS = f"""
<style>
:root {{ --ink:{INK}; --ink2:{INK_2}; --muted:{MUTED}; --bg:{BG}; --surface:{SURFACE}; --surface2:{SURFACE_2};
        --border:{BORDER}; --accent:{ACCENT}; --accent-soft:{ACCENT_SOFT}; }}
.block-container {{ padding-top: 2.2rem; max-width: 1180px; }}
h1, h2, h3, .serif {{ font-family: "Copernicus", "Tiempos Headline", Georgia, "Times New Roman", serif !important;
                      font-weight: 500 !important; letter-spacing: -0.01em; color: var(--ink); }}
[data-testid="stSidebar"] {{ border-right: 1px solid var(--border); }}
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2 {{ font-size: 1.35rem; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ transition: box-shadow .2s ease, border-color .2s ease; }}
div[data-testid="stVerticalBlockBorderWrapper"]:hover {{ border-color: #d6d2c4; box-shadow: 0 2px 10px rgba(31,30,29,.05); }}
button[kind="primary"] {{ border-radius: 10px !important; font-weight: 500; }}

.pv-hero {{ margin: 0 0 1.2rem 0; }}
.pv-eyebrow {{ font-size: .78rem; text-transform: uppercase; letter-spacing: .08em; color: var(--accent); font-weight: 600; }}
.pv-hero h1 {{ font-size: 2.3rem; line-height: 1.15; margin: .25rem 0 .4rem 0; }}
.pv-hero p {{ color: var(--ink2); font-size: 1.02rem; max-width: 760px; margin: 0; }}

.pv-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 16px 18px;
           transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease; }}
.pv-card:hover {{ transform: translateY(-2px); box-shadow: 0 6px 18px rgba(31,30,29,.07); border-color: #d6d2c4; }}
.pv-label {{ font-size: .76rem; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; font-weight: 600; }}
.pv-value {{ font-family: Georgia, serif; font-size: 1.3rem; line-height: 1.3; color: var(--ink); margin-top: 2px; }}
.pv-sub {{ font-size: .84rem; color: var(--ink2); margin-top: 2px; }}
.pv-grid {{ display: grid; gap: 12px; }}

/* Verdict */
.pv-verdict {{ border-radius: 18px; padding: 22px 24px; border: 1px solid var(--border); background: var(--surface);
              display: grid; grid-template-columns: auto 1fr; gap: 18px; align-items: start;
              animation: pv-rise .45s ease both; }}
.pv-verdict .icon {{ width: 52px; height: 52px; border-radius: 14px; display: grid; place-items: center;
                    font-size: 1.5rem; font-weight: 700; }}
.pv-verdict .tag {{ display: inline-block; font-size: .78rem; font-weight: 700; letter-spacing: .07em;
                   padding: 3px 10px; border-radius: 999px; }}
.pv-verdict h2 {{ margin: .35rem 0 .2rem 0 !important; font-size: 1.6rem !important; }}
.pv-verdict .meaning {{ color: var(--ink2); margin-bottom: .6rem; }}
.pv-verdict .why {{ color: var(--ink); line-height: 1.55; font-size: .96rem; border-top: 1px solid var(--border);
                   padding-top: .7rem; }}

/* Pipeline */
.pv-flow {{ display: grid; grid-template-columns: 1fr 1.4fr 1fr; gap: 14px; align-items: center; }}
.pv-flow.single {{ grid-template-columns: 1fr 1fr; }}
.pv-col {{ display: grid; gap: 10px; min-width: 0; }}
.pv-node, .pv-card, .pv-feed div {{ min-width: 0; overflow-wrap: anywhere; }}
.pv-grid > * {{ min-width: 0; }}
.pv-node {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px;
           position: relative; transition: all .3s ease; }}
.pv-node .name {{ font-weight: 600; color: var(--ink); font-size: .92rem; display: flex; gap: 8px; align-items: center; }}
.pv-node .job {{ font-size: .76rem; color: var(--muted); }}
.pv-node .detail {{ font-size: .78rem; color: var(--ink2); margin-top: 4px; min-height: 1em;
                   white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.pv-node .count {{ margin-left: auto; font-size: .72rem; color: var(--muted); font-weight: 500; }}
.pv-dot {{ width: 9px; height: 9px; border-radius: 50%; background: #cfcbbf; flex: none; }}
.pv-node.working {{ border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }}
.pv-node.working .pv-dot {{ background: var(--accent); animation: pv-pulse 1s ease-in-out infinite; }}
.pv-node.done .pv-dot {{ background: #3c7a4a; }}
.pv-node.failed {{ border-color: #b3432b; }}
.pv-node.failed .pv-dot {{ background: #b3432b; }}
.pv-node.waiting {{ opacity: .6; }}
.pv-arrow {{ text-align: center; color: var(--muted); font-size: 1.2rem; }}

/* Cost meter */
.pv-meter {{ height: 8px; background: var(--surface2); border-radius: 999px; overflow: hidden; margin-top: 6px; }}
.pv-meter > div {{ height: 100%; background: var(--accent); border-radius: 999px; transition: width .4s ease; }}

/* Activity feed */
.pv-feed {{ font-size: .84rem; color: var(--ink2); display: grid; gap: 6px; }}
.pv-feed div {{ padding: 6px 10px; border-radius: 8px; background: var(--surface2); animation: pv-rise .3s ease both; }}
.pv-feed b {{ color: var(--ink); font-weight: 600; }}

/* Chips */
.pv-chip {{ display: inline-block; font-size: .74rem; padding: 2px 9px; border-radius: 999px; margin: 2px 4px 2px 0;
           background: var(--surface2); color: var(--ink2); border: 1px solid var(--border); font-family: ui-monospace, monospace; }}
.pv-chip.src {{ font-family: inherit; font-weight: 600; background: var(--accent-soft); color: var(--accent); border-color: transparent; }}
.pv-pill {{ display: inline-block; font-size: .74rem; font-weight: 600; padding: 2px 9px; border-radius: 999px; }}

@keyframes pv-pulse {{ 0%,100% {{ transform: scale(1); opacity: 1; }} 50% {{ transform: scale(1.5); opacity: .5; }} }}
@keyframes pv-rise {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}
@media (max-width: 800px) {{ .pv-flow {{ grid-template-columns: 1fr; }} .pv-arrow {{ transform: rotate(90deg); }} }}
</style>
"""


def hero(eyebrow: str, title: str, text: str) -> str:
    return (f'<div class="pv-hero"><div class="pv-eyebrow">{escape(eyebrow)}</div><h1>{escape(title)}</h1>'
            f"<p>{escape(text)}</p></div>")


def tiles(items: list[tuple[str, str, str]], columns: int | None = None) -> str:
    cols = columns or len(items)
    cards = "".join(f'<div class="pv-card"><div class="pv-label">{escape(a)}</div><div class="pv-value">{escape(b)}</div>'
                    f'<div class="pv-sub">{escape(c)}</div></div>' for a, b, c in items)
    # Up to `cols` per row, wrapping onto more rows in a narrow window
    return (f'<div class="pv-grid" style="grid-template-columns:repeat(auto-fit,minmax(max(210px,calc(100% / {cols} - 12px)),1fr))">'
            f"{cards}</div>")


def verdict(label: str, colour: str, meaning: str, pair: str, rationale: str) -> str:
    fg, bg, icon = VERDICT.get(colour, VERDICT["gray"])
    why = f'<div class="why">{escape(rationale)}</div>' if rationale else ""
    return (f'<div class="pv-verdict" style="border-color:{bg};box-shadow:0 0 0 4px {bg}55">'
            f'<div class="icon" style="background:{bg};color:{fg}">{icon}</div><div>'
            f'<span class="tag" style="background:{bg};color:{fg}">{escape(label)}</span>'
            f'<h2>{escape(pair)}</h2><div class="meaning">{escape(meaning)}</div>{why}</div></div>')


def _node(stage: str, s: dict[str, Any], name: str, job: str) -> str:
    count = f'<span class="count">{s["tools"]} tool call{"s" if s["tools"] != 1 else ""}</span>' if s["tools"] else ""
    status = {"waiting": "waiting", "working": "working…", "done": "", "failed": ""}[s["state"]]
    detail = escape(s["detail"]) if s["detail"] else escape(status)
    return (f'<div class="pv-node {s["state"]}"><div class="name"><span class="pv-dot"></span>{escape(name)}{count}</div>'
            f'<div class="job">{escape(job)}</div><div class="detail">{detail}</div></div>')


def pipeline(state: dict[str, dict[str, Any]], names: dict[str, str], jobs: dict[str, str]) -> str:
    node = {k: _node(k, v, names[k], jobs[k]) for k, v in state.items()}
    if "single" in state:
        return f'<div class="pv-flow single">{node["normalize"]}{node["single"]}</div>'
    specialists = "".join(node[k] for k in ("faers", "label", "literature", "trials"))
    end = node["writer"] + (node["critic"] if "critic" in node else "")
    return (f'<div class="pv-flow"><div class="pv-col">{node["normalize"]}</div>'
            f'<div class="pv-col">{specialists}</div><div class="pv-col">{end}</div></div>')


def meter(cost: float, limit: float, seconds: float) -> str:
    pct = min(100.0, 100 * cost / limit) if limit else 0
    return (f'<div class="pv-card"><div style="display:flex;justify-content:space-between">'
            f'<span class="pv-label">Cost so far</span><span class="pv-sub">{seconds:.0f} s</span></div>'
            f'<div class="pv-value">${cost:.4f}<span class="pv-sub"> of ${limit:.2f} limit</span></div>'
            f'<div class="pv-meter"><div style="width:{pct:.1f}%"></div></div></div>')


def feed(lines: list[tuple[str, str]]) -> str:
    return '<div class="pv-feed">' + "".join(f"<div><b>{escape(a)}</b> {escape(b)}</div>" for a, b in lines) + "</div>"


def chips(ids: list[str], sources: list[str]) -> str:
    src = "".join(f'<span class="pv-chip src">{escape(s)}</span>' for s in sorted(set(sources)))
    return src + "".join(f'<span class="pv-chip">{escape(i)}</span>' for i in ids)


def pill(text: str, fg: str, bg: str) -> str:
    return f'<span class="pv-pill" style="color:{fg};background:{bg}">{escape(text)}</span>'
