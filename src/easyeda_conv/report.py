"""What a conversion says of itself, as one HTML file without scripts, in Chinese and English."""

from __future__ import annotations

import html
from collections.abc import Iterable
from typing import Any

import shapely
from shapely.geometry.base import BaseGeometry

from .chinese import sentence, word
from .proof import TOLERANCE, Layer

STYLE = """
:root{--ink:#1c2127;--soft:#69727d;--line:#dde1e6;--paper:#fff;--good:#0b7a43;--bad:#b3261e;--copper:#9aa3ad;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--ink:#e6e9ed;--soft:#98a2ad;--line:#343b43;--paper:#15181c;--good:#4cc38a;--bad:#ff8a80;--copper:#6d7782}}
body{font:15px/1.55 system-ui,"Microsoft YaHei",sans-serif;color:var(--ink);background:var(--paper);max-width:1080px;margin:32px auto;padding:0 20px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:34px 0 8px}small,.soft{color:var(--soft);font-weight:400;font-size:13px}
.good{color:var(--good)}.bad{color:var(--bad)}.verdict{font-size:18px;margin:14px 0}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:5px 10px 5px 0;border-bottom:1px solid var(--line);vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}code{font:13px ui-monospace,Consolas,monospace;word-break:break-all}
ul{padding-left:20px;margin:6px 0}.layers{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px}
figure{margin:0}figcaption{font-size:13px;margin-bottom:4px}svg{width:100%;height:auto;border:1px solid var(--line)}
.both{fill:var(--copper)}.more{fill:var(--good);stroke:var(--good)}.less{fill:var(--bad);stroke:var(--bad)}"""


def _path(area: BaseGeometry, fine: float) -> str:
    """The area as the data of an SVG path, to `fine` mm."""
    polygons = [p for p in shapely.get_parts(shapely.get_parts(shapely.simplify(area, fine))) if p.geom_type == "Polygon"]
    return "".join("M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in ring.coords[:-1]) + "Z" for p in polygons for ring in (p.exterior, *p.interiors))


def picture(layer: Layer, box: tuple[float, float, float, float]) -> str:
    """The layer as KiCad's file has it; green is what EasyEDA's file has beyond it, red what it lacks."""
    x0, y0, x1, y1 = box
    wide, high = x1 - x0 + 2, y1 - y0 + 2
    fine = max(wide, high) / 3000
    marks = "".join(f'<path class="{kind}" stroke-width="{fine * 6:.3f}" d="{_path(area, fine)}"/>'
                    for kind, area in (("more", layer.off.more), ("less", layer.off.less)) if not area.is_empty)
    return (f'<svg viewBox="{x0 - 1:.2f} {-y1 - 1:.2f} {wide:.2f} {high:.2f}" role="img" aria-label="{html.escape(layer.name)}">'
            f'<g transform="scale(1 -1)" fill-rule="evenodd"><path class="both" d="{_path(layer.here, fine)}"/>{marks}</g></svg>')


def _row(cells: Iterable[Any], tag: str = "td") -> str:
    """A table's row; numbers stand on the right."""
    return "<tr>" + "".join(f'<{tag} class="n">{c}</{tag}>' if isinstance(c, (int, float)) or tag == "th" and i else f"<{tag}>{c}</{tag}>"
                            for i, c in enumerate(cells)) + "</tr>"


def _list(lines: Iterable[str]) -> str:
    """The lines in Chinese, each with its own words below."""
    return "<ul>" + "".join(f"<li>{html.escape(said)}{f'<br><small>{html.escape(line)}</small>' if said != line else ''}</li>"
                            for line, said in ((line, sentence(line)) for line in lines)) + "</ul>"


def page(report: dict[str, Any]) -> str:
    """The report of a conversion as a page."""
    layers: list[Layer] = report.get("proof") or []
    off, differs = [layer.name for layer in layers if not layer.off.same], report.get("differs") or []
    parts = [f"<h1>{html.escape(report['title'])}</h1>",
             f"<p class=soft>{html.escape(' + '.join(report['source']['files']))} → <code>{html.escape(report.get('written') or report['checked'])}</code><br>"
             f"sha256 <code>{report['sha256']}</code><br>{html.escape(', '.join(report['made_with']))}</p>"]
    if off:
        parts.append(f"<p class='verdict bad'>有 {len(off)} 层与源工程不一致 / {len(off)} layers differ from the source: {html.escape(', '.join(off))}</p>")
    if differs:
        parts += [f"<p class='verdict bad'>有 {len(differs)} 类对象与源工程不一致 / Objects that differ from the source's:</p>", _list(differs)]
    if not off and not differs:
        parts.append("<p class='verdict good'>读回的工程与源工程一致 / The project read back is the source's</p>")
    if at := report.get("whole_board_off_mm"):
        parts.append(f"<p>整块 PCB 在图纸上平移了 {at[0]}, {at[1]} mm，不影响生产；已对齐后再比对。 / The whole board lies {at[0]}, {at[1]} mm elsewhere on its sheet, which no factory sees: compared after moving it back.</p>")
    parts += ["<h2>逐项对比 <small>Objects of the source that were compared: nets, places, sizes</small></h2><table>",
              *(_row((html.escape(word(what)), n)) for what, n in report["compared"].items()), "</table>"]
    if layers:
        box = shapely.union_all([layer.here.envelope for layer in layers if not layer.here.is_empty] or [shapely.Point(0, 0)]).bounds
        parts += [f"<h2>Gerber 逐层对比 <small>EasyEDA's own Gerber files against KiCad's of the source, tolerance {TOLERANCE} mm</small></h2><table>",
                  _row(("层 / layer", "面积 / area, mm²", "多出 / more, mm²", "缺少 / less, mm²", "偏差 / within, mm"), "th"),
                  *(_row((f"<span class={'good' if x.off.same else 'bad'}>{'✓' if x.off.same else '✗'}</span> {html.escape(word(x.name))}",
                          *(round(v, 3) for v in (x.off.area, x.off.more.area, x.off.less.area)),
                          x.off.within if x.off.within is not None else "&gt; 0.5")) for x in layers), "</table>",
                  "<p class=soft>灰色：一致；绿色：多出；红色：缺少。铺铜与文字不参与对比。 / Grey: the same; green: more; red: less. "
                  "Poured copper and texts are left out: each program pours by its own rules and has its own letters.</p><div class=layers>",
                  *(f"<figure><figcaption>{html.escape(word(x.name))}</figcaption>{picture(x, box)}</figure>" for x in layers), "</div>"]
    if editor := report.get("editor"):
        parts += ["<h2>嘉立创EDA检查 <small>What EasyEDA says of the project</small></h2><table>",
                  *(_row((html.escape(word(k.replace("_", " ").lower())), v if isinstance(v, int) else html.escape(_said(v)))) for k, v in editor.items()), "</table>"]
    for title, key in (("转换中的改动 <small>Changed on the way</small>", "changed"), ("未转换 <small>Not carried over</small>", "not_carried"),
                       ("源工程自身的不一致 <small>Where the source's own sheets and board differ</small>", "source_sheets_and_board_differ")):
        if lines := report.get(key):
            parts += [f"<h2>{title}</h2>", _list([lines] if isinstance(lines, str) else lines)]
    return (f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{html.escape(report['title'])}</title><style>{STYLE}</style></head><body>{''.join(parts)}</body></html>\n")


def _said(value: Any) -> str:
    """A value of the editor's part in words."""
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items()) or "-"
    return ", ".join(map(str, value)) or "-"


def lines(report: dict[str, Any]) -> list[str]:
    """The report in a few lines for a terminal."""
    layers: list[Layer] = report.get("proof") or []
    off = [layer for layer in layers if not layer.off.same]
    differs = report.get("differs") or []
    found = [f"written   {report['written']}" if "written" in report else f"checked   {report['checked']}",
             "compared  " + ", ".join(f"{n} {what}" for what, n in report["compared"].items()) + (": all equal" if not differs else ""),
             *(f"DIFFERS   {line}" for line in differs)]
    if at := report.get("whole_board_off_mm"):
        found.append(f"          the whole board lies {at[0]}, {at[1]} mm elsewhere on its sheet: compared after moving it back")
    if layers and not off:
        found.append(f"Gerber    {len(layers)} of {len(layers)} layers agree within {max(layer.off.within or 0 for layer in layers)} mm")
    found += [f"Gerber    {x.name} DIFFERS: {x.off.more.area:.3f} mm² more, {x.off.less.area:.3f} mm² less, beyond {TOLERANCE} mm" for x in off]
    if editor := report.get("editor"):
        found.append(f"EasyEDA   {editor['drc_errors']} DRC errors" + (
            f"; KiCad's check of the source: {_said(editor['kicad_finds_in_the_source'])}" if "kicad_finds_in_the_source" in editor else ""))
    return found + [f"changed   {line}" for line in report.get("changed") or ()]
