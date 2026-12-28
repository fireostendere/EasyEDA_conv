# easyeda-conv：多格式 EDA 工程转嘉立创EDA，并自证一致

[English](README.md) · **简体中文** · [Русский](README.ru.md)

[示例工程](cases/README.md)和[公开工程实测结果](docs/results.md)两页为英文。

把 Altium、KiCad、Eagle、PADS、OrCAD/Allegro 等工程转成嘉立创EDA专业版工程，原理图和 PCB 一起转；其他工具的 PCB 可以通过它们导出的 ODB++ 转换。**每次都证明没有搬错**：

- **读回比对**：写出的工程重新读回，网络、引脚、焊盘、走线、过孔、孔、丝印逐项与源工程比对。有一处不同就不输出文件。
- **Gerber 自证**：源工程由 KiCad 导出 Gerber，迁移后的工程由嘉立创EDA自己导出 Gerber，两套生产文件逐层按面积对比。
- **DRC 归因**：在编辑器里铺铜并运行 DRC，把源工程本来就断开的网络和迁移后才断开的网络分开列出。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/proof-dark.png">
  <img alt="同一块板的顶层铜：Altium 源工程、转换后的嘉立创EDA工程，以及两者重叠后没有差异" src="docs/proof-light.png">
</picture>

[演示视频](https://github.com/fireostendere/EasyEDA_conv/releases/download/demo-video/easyeda-conv-demo.mp4)（3 分 54 秒，中文旁白和字幕，MP4，56 MB）：转换一个工程、检查被改动过的工程、拒绝损坏的文件，以及实测结果。

## 解决什么问题

编辑器自带的导入会打开文件，但不会告诉你哪里搬错了。一个可以自己复现的例子：KiCad 10 自带示例 `ecc83-pp` 用自带导入迁移后，PCB 完全正确，原理图上两个 `PWR_FLAG` 却被并成一个网络，电源与 GND 短接。

```
> easyeda-conv ecc83-pp.kicad_pcb --check 自带导入的结果.epro2
  DIFFERS   sheets: 3 pins differ, such as C1.1: 'Net-(P3-P1)' in the source, 'GND' here
  Gerber    10 of 10 layers agree within 0.001 mm
  exit 3
```

`--check` 可以检查任何方式得到的嘉立创EDA工程：自带导入、其他工具、手工修改都可以。

## 三步开始

需要 Windows 10/11、Python 3.11 以上，以及：

| 软件 | 作用 |
|---|---|
| 嘉立创EDA专业版 4.x 客户端（[下载](https://lceda.cn/page/download)） | 用它自带的命令行导入、铺铜、DRC、导出 Gerber；全程无窗口，不需要插件 |
| KiCad（[下载](https://www.kicad.org/download/)） | 读取源工程，并导出作对照的 Gerber。KiCad 工程用 10.x；ODB++ 用 10.x 或 11.0 均可；其他工具的工程需要 11.0（目前是[测试版](https://downloads.kicad.org/kicad/windows/explore/nightlies)，可以与 10.x 并存） |

```
pip install "easyeda-conv[node] @ https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip"
easyeda-conv doctor
easyeda-conv 工程.PrjPcb --out 新工程.eprj2 --report 报告.html --lang zh
```

`[node]` 会一并安装 Node.js（嘉立创EDA自带的导入程序靠它运行）；PATH 里已有 `node` 时可以省去。`doctor` 会逐项检查环境，缺什么就说什么。没有 Python 也可以用 [uv](https://docs.astral.sh/uv/)：`uv tool install "easyeda-conv[node] @ https://github.com/fireostendere/EasyEDA_conv/archive/refs/heads/main.zip"`。

常用命令：

```
easyeda-conv board.kicad_pcb --out new.eprj3          # 文件夹形式的工程，适合 Git
easyeda-conv board.brd board.sch --out new.epro2      # 用于导入的压缩包
easyeda-conv job.tgz --out new.eprj2                  # 任何工具导出的 ODB++：文件夹、.zip 或 .tgz
easyeda-conv board.brd --check other.eprj2            # 不转换，只检查已有的工程
easyeda-conv new.eprj3 --out kicad/                   # 反向：嘉立创EDA工程转成 KiCad 工程
```

退出码：`0` 一致；`2` 拒绝，没有写出任何文件；`3` 工程已写出（或已检查），但有不一致，报告中逐项列出。`--report` 可以输出 `.html`（带每层图片，见[示例](docs/report.png)；加上 `--lang zh` 为中文，附英文原文）或 `.json`（用于 CI）。

## 交给 AI 助手

转换和比对都由程序完成，不接入大模型也能完整使用。大模型是可选的：它听懂用户的话，自己运行命令，再把报告讲清楚；工程是否一致，始终由程序判断。

把 [`skills/easyeda-conv`](skills/easyeda-conv/SKILL.md) 文件夹放进 Agent 的 Skill 目录（OpenCode 是 `~/.config/opencode/skills/`），然后直接说：

> 把 altium 文件夹里的工程转成嘉立创EDA工程，并告诉我能不能放心用。

| 模型 | Agent | 转换一个 Altium 工程 | 检查一个走线被移动 0.1 mm 的工程 |
|---|---|---|---|
| DeepSeek V4.1 Flash（免费版） | OpenCode 2.2.5 | 5 / 5 次正确：一致，但有 4 条间距规则没有迁移 | 5 / 5 次正确：不能直接打样，指出网络、层和移动量 |

其中 4 次为中文对话，1 次为英文。样例、预期结果和复现步骤：[cases/agent](cases/agent/README.md)（英文）；一次完整的[中文对话](cases/agent/deepseek-v4.1-flash.zh-CN.md)。

## 支持的来源格式

| 来源 | 文件 | 原理图 | PCB | 实测公开工程 | 已转换 | Gerber 每层一致 / 可比的工程 |
| --- | --- | --- | --- | --- | --- | --- |
| KiCad 5–11 | `.kicad_pcb` + `.kicad_sch` | ✓ | ✓ | 18 | 18 | 18/18 |
| Altium Designer | `.PrjPcb`，或 `.PcbDoc` + `.SchDoc` | ✓ | ✓ | 25 | 25 | 25/25 |
| Eagle | `.brd` + `.sch` | ✓ | ✓ | 31 | 31 | 31/31 |
| PADS | `.asc` + `.txt` | ✓ | ✓ | 6 | 6 | 6/6 |
| OrCAD / Allegro | `.dsn`，`.brd` | ✓ | ✓ | 7 | 7 | 6/6 |
| DipTrace | `.dip` + `.dch` | ✓ | ✓ | 4 | 3 | 3/3 |
| CADSTAR | `.cpa` + `.csa` | ✓ | ✓ | 2 | 2 | 2/2 |
| P-CAD | `.pcb` + `.sch` | ✓ | ✓ | 1 | 1 | – |
| gEDA / Lepton | `.pcb` + `.sch` | ✓ | ✓ | 3 | 3 | 3/3 |
| Sprint-Layout | `.lay6` | – | ✓ | 6 | 6 | 6/6 |
| Fabmaster | `.txt`、`.fab` | – | ✓ | 1 | 1 | 1/1 |
| Protel Autotrax | `.pcb` | – | ✓ | 2 | 2 | 2/2 |
| **ODB++（任何能导出它的工具）** | 文件夹、`.zip`、`.tgz` | – | ✓ | 69 | 66 | 66/66 |
| **合计** |  |  |  | **175** | **171** | **169/169** |

## 目标验收表

| 目标 | 验收标准 | 验证方法 | 结果（2026-12-26，`949c882`；1 个工程用 `a38bd4c` 重测） |
|---|---|---|---|
| 多格式迁移 | 主流 EDA 的公开工程可以转换，原理图与 PCB 一起 | `python cases/run.py --projects` | 175 个公开工程中 171 个完成转换；未转换的逐个说明原因 |
| 读回一致 | 输出的工程与源工程逐项相同，否则不输出 | 同上，每次转换自动执行 | 171 个工程共 776,527 个对象全部一致 |
| Gerber 自证 | 两套 EDA 的生产文件逐层相差不超过 0.02 mm（ODB++ 的阻焊、钢网层：0.05 mm） | 同上 | 1864 / 1864 层一致：1793 层在 0.02 mm 以内，71 个 ODB++ 阻焊层在 0.05 mm 以内（嘉立创EDA会把开窗的角变圆）；169 / 169 个工程全部层一致（另外 2 个没有可比的层：只有原理图，或没有板框和焊盘） |
| DRC 归因 | 迁移后才断开的网络单独列出 | 同上，`OPEN_ONLY_HERE` | 1 个工程有这样的网络，已在报告中列出 |
| 异常输入 | 损坏的文件：说明原因，退出码 2，不留下文件 | `python cases/run.py broken` | 通过 |
| 发现错误 | 一条走线移动 0.1 mm：指出层和对象，退出码 3 | `python cases/run.py moved` | 通过 |
| 检查他人的结果 | 自带导入把电源与 GND 短接：`--check` 报告，退出码 3 | `python cases/run.py imported` | 通过 |
| 双向 | 嘉立创EDA工程转回 KiCad 并一致 | `python cases/run.py back` | 通过 |
| 未见过的输入 | 版本冻结后首次运行的 ODB++，结果原样公布 | [docs/results.md](docs/results.md) | 首次 29 / 38 个全部层一致；修正后，含铜层的 35 个全部一致 |

8 个案例的输入文件都在仓库中：[cases](cases/README.md)。

![检查出一条被移动 0.1 mm 的走线（局部放大）：红色为原位置，绿色为现位置](docs/report-moved.png)

## 与编辑器自带导入的对比

用编辑器菜单的默认设置导入同一批工程，再用 `--check` 检查。整块 PCB 的平移和坐标原点不算差异。

| 来源 | 工程 | 自带导入：无法得到可检查的工程 | 自带导入：每层一致 | 自带导入：铜层与孔一致 | 自带导入：原理图有引脚网络不同 | **本工具：每层一致** |
| --- | --- | --- | --- | --- | --- | --- |
| KiCad | 18 | 0 | 5 | 16 | 10 | 18 |
| Altium | 25 | 0 | 0 | 20 | 1 | 25 |
| Eagle | 28 | 6 | 0 | 6 | 9 | 28 |

KiCad 工程以源工程本身为参考；Altium 和 Eagle 以 KiCad 11 读取的结果为参考，因此“不同”不一定是自带导入的错误，但下单前值得逐处确认。本工具的初稿同样来自编辑器的转换引擎：它完成了大部分工作，本工具负责检查和修正其余部分。每个工程的明细见 [docs/results.md](docs/results.md)。

## 工作原理

```mermaid
flowchart TD
  S[源工程] -->|KiCad 导入器| K[KiCad 工程]
  O[ODB++] -->|本工具读取| K
  K -->|编辑器自带转换引擎| D[初稿]
  K -->|本工具读取| F[事实：网络、焊盘、走线、规则…]
  D -->|按事实修正、补全| P[嘉立创EDA工程]
  P -->|重新读回| C{与事实一致？}
  C -->|否| X[拒绝输出]
  C -->|是| E[编辑器：铺铜、DRC、导出 Gerber]
  K -->|KiCad 导出 Gerber| G{逐层对比}
  E --> G
  G --> R[工程 + 报告]
```

初稿由编辑器自带的转换引擎生成，这样得到的对象与手工导入时相同；本工具再按源文件逐项修正它读错或丢掉的内容，例如过孔盖油、钢网开窗、盲埋孔的层、内层无盘、逐层不同的焊盘、自定义字形的丝印、规则表。Altium 的间距规则（按铜的种类、网络、网络类）和 Eagle 的设计规则由本工具直接从原文件读取，因为 KiCad 的导入器只取一个数。

KiCad 没有 ODB++ 导入器，ODB++ 由本工具自己读取：层叠、焊盘符号、网络、器件与引脚、钻孔、铣槽、板框，以及以负片绘制的电源层（板框减去图形）。ODB++ 里没有原理图，也没有设计规则：板上实际的最小间距小于嘉立创EDA默认值时，按实际值写入规则。

铺铜由嘉立创EDA按同一套规则重新计算，因此不参与逐层对比；它是否把该连的都连上，由 DRC 与源工程的连接关系比对得出。ODB++ 只有铺好的铜皮，没有铺铜设置，所以铜皮按原形状作为填充区写入，并且参与逐层对比；之后移动走线时它不会自动避让。如果编辑器的铺铜没有连上某个焊盘，而源工程连上了，工具会补一小段走线并写进报告。

## 嘉立创EDA 接入

全部通过专业版 4.x 自带的命令行（`lceda-pro` / `easyeda-pro`）完成，不模拟鼠标，不需要 Bridge 插件：

| 步骤 | 接口 |
|---|---|
| 打开无窗口会话 | `open --headless`、`session`、`invoke` |
| 导入工程、保存 | `eda.sys_FileManager.importProjectByProjectFile`、`eda.pcb_Document.save` |
| 铺铜与 DRC | `eda.pcb_PrimitivePour`、`eda.pcb_Drc.check` |
| 网表 | `eda.sch_Netlist.getNetlist` |
| 生产文件 | `eda.pcb_ManufactureData.getGerberFile` |
| 工程文件 | 直接读写 `.eprj3`、`.eprj2`、`.epro2` |

国内版 4.1.140 与国际版 4.1.128 均已实测。

## 与 makePCB 配合

[makePCB](https://github.com/fireostendere/makePCB) 按制造与布线规则检查 PCB，整理走线，并把修改写回嘉立创EDA工程的副本。makePCB 用 easyeda-conv 的读取模块读文件，两个程序通过文件配合：

```
easyeda-conv 工程.PrjPcb --out board.eprj2                        # 本工具：其他工具的工程转嘉立创EDA
makepcb board.eprj2                                               # makePCB：逐项检查
makepcb-cleanup board.eprj2 --out plan.json                       # makePCB：走线整理方案
makepcb-easyeda-apply board.eprj2 plan.json --out edited.eprj2    # makePCB：写入工程副本
easyeda-conv edited.eprj2 --out kicad/                            # 需要时，再由本工具转成 KiCad 工程
```

请使用 `.eprj2`：其中的铺铜已由编辑器完成。

## 已知限制

- 铺铜按嘉立创EDA的规则重新计算，形状与源工程不会完全相同（ODB++ 除外）。
- 文字使用嘉立创EDA的字体，不参与逐层对比；位置和内容会保留。
- 嘉立创EDA没有对应概念的规则（例如只针对某个器件或某一层的间距）会列在报告的“转换中的改动”里。
- 极少数由铺铜形成的连接，在嘉立创EDA重新铺铜后会断开；报告会在 `OPEN_ONLY_HERE` 中列出这些网络。
- ODB++ 只有 PCB：没有原理图和设计规则；阻焊、钢网开窗的圆角与源文件最多相差 0.05 mm。
- 其他工具的工程由 KiCad 11 的导入器读取；它读错的内容，本工具无法发现。
- 命令行版 KiCad 11 目前是测试版，偶尔会崩溃，本工具会自动重试。

## 开发

```
pip install -e ".[node]" pytest
python -m pytest            # 不需要 KiCad 和编辑器
python cases/run.py         # 需要两者
```

## 来源声明

本仓库新建于 2026-12-25。最初的提交来自作者本人的开源项目 [makePCB](https://github.com/fireostendere/makePCB)（Apache-2.0），保留真实日期：

- 嘉立创EDA专业版读取器、KiCad 和 DipTrace 转换器写于 2026-12-21 至 2026-12-23；
- `geom.py`、`text.py`、`xml_load.py`、`board_reader.py`、`schematic_reader.py` 是该项目较早的基础代码，写于 2026-11-28 以后，在一次提交中从 makePCB 的 `f294629` 带入。

此后的全部内容都在本仓库完成：Altium、Eagle、PADS、Allegro、Sprint-Layout 等格式，Gerber 自证，`--check`，规则读取，报告，验收案例。

## 许可证

本项目使用 [Apache-2.0](LICENSE)。`cases` 中的示例工程属于各自的作者，保留原许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。参与开发见 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目是独立项目，与嘉立创、KiCad、Altium 等厂商没有隶属关系；文中的产品名称是其所有者的商标。
