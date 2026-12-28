---
name: easyeda-conv
description: 把 Altium、KiCad、Eagle、PADS、OrCAD/Allegro、CADSTAR、P-CAD、DipTrace、Sprint-Layout 等 PCB 工程，或任何工具导出的 ODB++，迁移到嘉立创EDA专业版（.eprj3 / .eprj2 / .epro2），或检查一个已经迁移的嘉立创EDA工程是否与源工程一致，或把嘉立创EDA工程转成 KiCad 工程。Use when the user wants to import, convert or migrate a PCB project into EasyEDA Pro / LCEDA, to verify such an import, or to turn an EasyEDA Pro project into a KiCad project.
---

# 迁移 PCB 工程到嘉立创EDA，并给出证据

用命令 `easyeda-conv` 完成，不要自己改写工程文件，也不要在编辑器里手动点导入。

## 1. 检查环境

```
easyeda-conv doctor
```

- 命令不存在：`pip install https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip`（Windows，Python 3.11+）。
- 出现 `missing`：把这一行原样告诉用户。KiCad 和嘉立创EDA专业版需要用户自己安装；KiCad 工程需要 KiCad 10，其他工具的工程需要 KiCad 11，ODB++ 两者均可。
- 程序装在别处时用 `--editor` 和 `--kicad-cli` 指定路径。

## 2. 选择输入和输出

| 源工程 | 交给命令的文件 |
|---|---|
| Altium | `.PrjPcb`；没有工程文件时给 `.PcbDoc` 和全部 `.SchDoc` |
| KiCad | `.kicad_pcb`（同名的原理图和规则会自动读取） |
| 其他工具 | PCB 文件，以及原理图文件；同名放在一起时给一个即可 |
| 上面没有的工具（Xpedition、Fusion 360 等） | 请用户导出 ODB++，把文件夹、`.zip` 或 `.tgz` 交给命令；只有 PCB，没有原理图 |
| 嘉立创EDA → KiCad | `.eprj3`、`.eprj2` 或 `.epro2`，`--out` 给一个新文件夹 |

输出由扩展名决定：`.eprj3` 是文件夹形式的工程，要放在单独的空文件夹里，例如 `--out new/new.eprj3`；`.eprj2` 是单个文件；`.epro2` 是用于导入的压缩包，不铺铜，也不运行 DRC。用户没有要求时用 `.eprj2`。

```
easyeda-conv 源文件... --out new.eprj2 --report report.json --report report.html
easyeda-conv 源文件... --check 已有工程.eprj2 --report check.json --report check.html     # 只检查，不写工程，也不运行 DRC
```

小板约 1 分钟，几千个焊盘的板可能超过 10 分钟：放到后台运行，不要中途终止，也不要对同一工程同时运行两次。源文件不会被修改。

## 3. 读结果

先看退出码：

| 退出码 | 含义 | 怎么说 |
|---|---|---|
| 0 | 工程与源工程一致 | 可以交付 |
| 2 | 拒绝，没有写出文件 | 转述 `ERROR` 后的原因，不要声称已完成 |
| 3 | 工程已写出或已检查，但有不一致 | 逐条转述 `DIFFERS`，由用户决定是否使用 |

Windows PowerShell 5.1 中，命令末尾加 `; exit $LASTEXITCODE`，否则 2 和 3 都会变成 1；读报告用 `Get-Content -Raw -Encoding UTF8`，否则中文会变成乱码。

再看 `report.json`：

- `compared`：逐项比对过的对象数量。
- `differs`：不一致的内容；没有这个字段或为空表示没有。括号里是例子：先是网络或位号，再是坐标和尺寸（mm，Y 轴向上）；走线依次为起点、终点、线宽。
- `proof`：逐层 Gerber 对比；`same` 为 `false` 的层要报告，`more_mm2` / `less_mm2` 是多出和缺少的面积，`within_mm` 是偏差的上限，单位 mm（为空表示超过最大档位，通常是整块图形多出或缺少）。
- `editor.drc_errors`、`editor.drc`：嘉立创EDA的 DRC，只有输出 `.eprj2` 或 `.eprj3` 时才有；`--check` 和 `.epro2` 没有 `editor` 部分，要说明没有运行 DRC。`editor.kicad_finds_in_the_source` 是 KiCad 对源工程的同类检查结果，只在 DRC 有错误时出现：源工程本来就有的问题不是迁移造成的。
- `editor.open_in_the_source_too`：源工程本来就没有连通的网络；`editor.OPEN_ONLY_HERE`：迁移后才断开的网络，必须告诉用户。
- `source_sheets_and_board_differ`：源工程自身的原理图与 PCB 不一致之处，不是迁移造成的，但要告诉用户。
- `whole_board_off_mm`：只在 `--check` 时出现，整块 PCB 在图纸上的平移量；不影响生产，已对齐后再比对。
- `changed`：为了让编辑器正确表达而改动的地方；`not_carried`：没有迁移的内容。

## 4. 回复用户

1. 一句话结论：一致、不一致，还是被拒绝。
2. 工程文件和 `.html` 报告的完整路径；在 WSL 中运行时写成 Windows 路径（`C:\...`）。
3. DRC 数量，并说明其中哪些是源工程本来就有的。
4. `changed` 和 `not_carried` 中会影响生产的条目，例如没有迁移的规则、补上的短走线。

不要说“铺铜完全一致”：铺铜由嘉立创EDA按同一套规则重新计算，不参与逐层对比（ODB++ 例外：铜皮按原形状写入，参与对比，但移动走线时不会避让）。下单之前请用户在编辑器里看一遍铺铜和文字。

## 常见情况

| 现象 | 处理 |
|---|---|
| `KiCad 11 ...` 未找到 | 从 https://downloads.kicad.org/kicad/windows/explore/nightlies 安装，可与 KiCad 10 并存；或用 `--kicad-cli` 指定 |
| `... is not there: a KiCad project is converted with its board` | 只有原理图的 KiCad 工程目前不能转换 |
| 输出文件夹不为空 | `.eprj3` 和 KiCad 输出都需要新的或空的文件夹；不要替用户删除已有内容，换一个名字 |
| 结果与编辑器自带导入不同 | 用 `--check` 检查自带导入得到的工程，对比两份报告 |
