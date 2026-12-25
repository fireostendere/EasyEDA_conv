"""The words of a report in Chinese. The converters speak English; what has no entry here stays as they say it."""

from __future__ import annotations

import re

WORDS = {
    "pins": "引脚", "pads": "焊盘", "tracks": "走线", "arcs": "圆弧走线", "vias": "过孔", "pours": "铺铜", "outline": "板框", "holes": "孔",
    "cut-outs": "挖槽", "keep-outs": "禁止区域", "copper shapes": "铜皮图形", "copper in footprints": "封装内铜皮", "differential pairs": "差分对",
    "areas of pads": "焊盘面积", "lands of pads": "逐层焊盘", "openings of pads": "焊盘开窗", "openings of vias": "过孔开窗",
    "openings of holes": "孔开窗", "figures on silkscreen, mask and stencil": "丝印、阻焊、钢网图形", "sheets": "原理图", "connections": "连接",
    "F.SilkS": "顶层丝印", "F.Paste": "顶层钢网", "F.Mask": "顶层阻焊", "F.Cu": "顶层铜", "B.Cu": "底层铜", "B.Mask": "底层阻焊",
    "B.Paste": "底层钢网", "B.SilkS": "底层丝印", "plated holes": "金属化孔", "edge, cut-outs and holes not plated": "板框、挖槽、非金属化孔",
    "open ends": "未连接处", "netlist pins": "网表引脚", "drc errors": "DRC 错误", "drc": "DRC 明细", "pours without copper": "没有铜的铺铜",
    "open in the source too": "源工程中已断开的网络", "open only here": "仅迁移后断开的网络", "kicad finds in the source": "KiCad 在源工程中发现",
}
GAPS = {"copper and copper": "铜与铜", "a hole and copper": "孔与铜", "copper and the board's edge": "铜与板边", "one hole and another": "孔与孔",
        "copper of two nets": "不同网络的铜", "two holes": "孔与孔", "a hole and copper of another net": "孔与其他网络的铜"}

SENTENCES = {
    "the poured copper itself: EasyEDA pours anew by its own rules": "铺铜的铜皮本身：由嘉立创EDA按规则重新铺",
    "the search words of KiCad's libraries": "KiCad 库的搜索关键词",
    "the custom rule (.*): EasyEDA has no such condition or limit": "自定义规则 {0}：嘉立创EDA没有这种条件或限制",
    "the clearance rule (.*): it speaks of more than nets and kinds of copper, EasyEDA has no such rule":
        "间距规则 {0}：条件不只涉及网络和铜的种类，嘉立创EDA没有对应规则",
    "the source gives no gap between (.*?)(?: for the whole board)?: EasyEDA's own rule stays": "源工程没有给出全板的{0}间距：保留嘉立创EDA的默认值",
    "(.*): drawn anew from KiCad's file, the importer has them otherwise": "{0}：按源文件重新绘制，导入引擎的结果不同",
    "pads drawn anew from KiCad's file, the importer has them otherwise": "焊盘：按源文件重新绘制，导入引擎的结果不同",
    "tracks shorter than (.*) mm under the end of another one, left out": "短于 {0} mm、被另一条走线端部盖住的走线，已省略",
    "tracks shorter than (.*) mm, now (.*) mm long": "短于 {0} mm 的走线，延长为 {1} mm",
    "tracks and areas on a copper layer the board does not have, left out": "位于板上不存在的铜层的走线和图形，已省略",
    "short tracks between pads that KiCad's pour joins and EasyEDA's does not": "源工程铺铜已连接而嘉立创EDA铺铜没有连接的焊盘：补短走线",
    "pours keep (.*) mm: all pour by (.*) mm": "铺铜间距有 {0} mm 几种：统一为 {1} mm",
    "keep-outs inside footprints, now on the board: they stop tracks, vias and pours, not parts":
        "封装内的禁止区域，改为放在板上：禁止走线、过孔、铺铜，不禁止器件",
    "areas of copper drawn in footprints on their pads, now on the board": "封装中画在焊盘上的铜皮，改为放在板上",
    "figures of copper in footprints, now on the board": "封装中的铜皮图形，改为放在板上",
    "round cut-outs of the board, holes there": "板上的圆形挖槽，改为孔",
    "the board alone: no sheets are given, the project has no schematic": "只有 PCB：没有提供原理图，工程中没有原理图",
    "the sheets alone: no board is given, the one in the project is empty": "只有原理图：没有提供 PCB，工程中的 PCB 为空",
    "the board alone: a job for the factory has no sheets and no rules": "只有 PCB：生产文件中没有原理图，也没有设计规则",
    "a job has no rules: the least gap on the board between (.*), (.*) mm, is the rule now": "生产文件没有设计规则：以板上{0}的最小间距 {1} mm 作为规则",
    "pours: their copper is here as areas, which do not flow around what you move": "铺铜：以固定铜皮的形式迁移，移动对象后不会自动避让",
    "openings of the mask and the stencil whose corners are now rounded by their margin, by less than (.*) mm":
        "阻焊、钢网开窗的直角按扩展量变为圆角，偏差小于 {0} mm",
    "lines whose pen has no width, drawn 0.1 mm wide": "线宽为 0 的线条，按 0.1 mm 绘制",
    "things drawn farther away than any board reaches, left out": "画在板外极远处的图形，已省略",
    "bar codes and texts this cannot read, left out": "条形码和无法识别的文字，已省略",
    "pins without copper, left out": "没有铜皮的引脚，已省略",
    "the job has no outline of the board, so none is drawn": "生产文件中没有板框，因此没有绘制",
    "cut-outs of which only the milled path is there: its line is taken for their edge": "只给出铣削路径的挖槽：以路径线作为槽的边缘",
    "lines drawn on every layer alike, off the board or along its edge, left out": "每一层都画有的相同线条（板外图框或板边线），已省略",
    "copper layers drawn in the negative: the board without what is drawn there": "负片铜层：按“板框减去图形”还原为铜皮",
    "thin lines on a milling layer that enclose nothing, left out": "铣削层上没有围成区域的细线，已省略",
    "nets of the board that join the same pins as a net of the sheets under another name: they have that name":
        "与原理图网络引脚相同但名称不同的 PCB 网络：采用原理图的名称",
    "pads without a net that have it now: another pad of their number is on it, and EasyEDA has one net for all of them":
        "原来没有网络的焊盘有了网络：同号的另一个焊盘在该网络上，嘉立创EDA中同号焊盘只有一个网络",
    "pads on several layers without a hole: a pad on each side of the board, copper on the layers inside":
        "跨多层但没有孔的焊盘：正反面各一个焊盘，内层为铜皮",
    "holes without plating with a land on some layers alone: they keep it, KiCad leaves it out of its Gerber files":
        "只在部分层有焊环的非金属化孔：保留焊环，KiCad 的 Gerber 中没有它",
    "pads drawn on the silkscreen, too, left out there: a factory cuts the silkscreen off where the mask is open":
        "同时画在丝印层的焊盘：丝印部分已省略，阻焊开窗处的丝印工厂本来就会去掉",
    "alignment targets, left out: EasyEDA has none": "对位标靶，已省略：嘉立创EDA没有这种对象",
    "lands of pads that differ from layer to layer and that EasyEDA has no shape for, now copper on the board":
        "逐层形状不同、且嘉立创EDA没有对应形状的焊盘：该层改为板上的铜皮",
    "vias with a land of another size on some layer: that of the upper side on all, EasyEDA has one":
        "各层焊环大小不同的过孔：统一采用上面一层的尺寸，嘉立创EDA只有一个尺寸",
    "vias that stand on another via: EasyEDA calls each a hole too near, so its check of hole to hole is off":
        "叠放的过孔：嘉立创EDA会把每个都报为孔距过近，因此关闭孔到孔检查",
    "parts with a height: it is in mm, as EasyEDA would take a bare number for mil": "带高度的器件：写明单位 mm，否则嘉立创EDA按 mil 理解",
    "parts with another text on the board than on the sheets: they have the designator of the sheets, the text is kept":
        "板上文字与原理图位号不同的器件：位号按原理图，文字保留",
    r"ERC marks \(PWR_FLAG\) left out: EasyEDA takes them for one net": "PWR_FLAG 标记，已省略：嘉立创EDA会把它们并成一个网络",
    "wires that lead nowhere: the net is named after its pin": "没有接到别处的导线：网络以其引脚命名",
    "unused pins drawn on one another in a symbol, moved apart": "符号中重叠的未用引脚，已分开",
    "wires that pass the end of another one without a junction, cut there: EasyEDA would join them":
        "经过另一条导线端点而没有节点的导线，在该处断开：否则嘉立创EDA会把它们连起来",
    "pins KiCad joins by name without a wire: each has a short wire with that name": "KiCad 只靠名称连接的引脚：各加一小段带该名称的导线",
    "pictures on the sheets": "原理图上的图片",
    r"layers that hold drawings, left out \(the edge of the board is the job's profile\): (.*)": "图纸类图层，已省略（板框取自 profile）：{0}",
    "(.*): on the board, not on the sheet": "{0}：在 PCB 上，不在原理图中",
    "(.*): on the sheet, not on the board": "{0}：在原理图中，不在 PCB 上",
    "(.*): (.*) on the sheet, (.*) on the board": "{0}：原理图中为 {1}，PCB 上为 {2}",
    "(.*): (.*) on the board, no such pin on the sheet": "{0}：PCB 上为 {1}，原理图中没有这个引脚",
    "(.*): two parts on the sheets have this designator, EasyEDA's own netlist gives one of them another or has neither":
        "{0}：原理图中有两个器件使用这个位号，嘉立创EDA的网表会给其中一个换号，或两个都不列出",
    "(.*): parts of the sheets have no number, EasyEDA gives them one": "{0}：原理图中的器件没有编号，由嘉立创EDA编号",
    "(.*): ([0-9]+) missing, such as (.*)": "{0}：缺少 {1} 个，例如 {2}",
    "(.*): ([0-9]+) that the source does not have, such as (.*)": "{0}：多出 {1} 个，例如 {2}",
    "(.*): ([0-9]+) pins differ, such as (.*): (.*) in the source, (.*) here": "{0}：{1} 个引脚不同，例如 {2}：源工程为 {3}，这里为 {4}",
    "connections: joined in the source, open here by the DRC: (.*)": "连接：源工程中连通、迁移后 DRC 报断开：{0}",
    "3D models: the project names them, their shapes are in EasyEDA's library": "3D 模型：工程中只有名称，外形在嘉立创EDA的库里",
}
_SENTENCES = [(re.compile(said), chinese) for said, chinese in SENTENCES.items()]


def word(text: str) -> str:
    """A name of the report's tables in both languages."""
    if inner := re.fullmatch(r"In(\d+)\.Cu", text):
        return f"内层铜 {inner[1]} / {text}"
    return f"{WORDS[text]} / {text}" if text in WORDS else text


def sentence(text: str) -> str:
    """A line of the report in Chinese; the line itself where there is no such sentence."""
    times = re.match(r"(\d+) x ", text)
    line = text[times.end():] if times else text
    for said, chinese in _SENTENCES:
        if found := said.fullmatch(line):
            return chinese.format(*(WORDS.get(g, GAPS.get(g, g)) for g in found.groups())) + (f"（{times[1]} 处）" if times else "")
    return text
