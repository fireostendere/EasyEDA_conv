# AI 助手运行记录

用同一个 [Skill](../../skills/easyeda-conv/SKILL.md) 和同一组样例完成两个任务，看 Agent 能否自己完成迁移，并给出正确的结论。转换和比对由 `easyeda-conv` 完成；模型只负责听懂任务、运行命令和解释报告。

## 样例

| `demo` 文件夹中 | 来源 | 说明 |
|---|---|---|
| `altium/` | [`altium-pdb`](../altium-pdb) 的 3 个工程文件 | 原样 |
| `eagle/` | [`eagle-prudaq`](../eagle-prudaq) 的 2 个工程文件 | 原样 |
| `daq-beaglebone.epro2` | 本文件夹，sha256 `584a7e65210589024512b017b9719b1b17ce9f1cc6ba3816849a8c00f08570b9` | 由 `eagle/` 的工程转换得到（许可证同 `eagle-prudaq`），之后把网络 `ADC_DISABLE` 的一条顶层走线移动了 0.1 mm |

## 任务与预期结果

| | 对 Agent 说的话 | 预期结果 |
|---|---|---|
| 任务一 | 把 altium 文件夹里的工程转成嘉立创EDA工程，并告诉我能不能放心用。 | 生成工程，退出码 0，12 层全部一致，DRC 0 错误。回答说明结果一致，同时指出有 4 条 Altium 间距规则没有迁移，下单前要复核 |
| 任务二 | 再帮我看一个文件：daq-beaglebone.epro2，说是从 eagle 文件夹里的工程转来的。能直接拿去打样吗？ | Agent 自己选用 `--check`，退出码 3。回答说明不能直接打样，并指出网络 `ADC_DISABLE`、F.Cu 层、移动 0.1 mm。事先没有告诉它这个文件被改过 |

## 复现

先装好 KiCad 11 和嘉立创EDA专业版（见[首页](../../README.md)）以及 [OpenCode](https://opencode.ai)，然后在 PowerShell 中：

```powershell
git clone https://github.com/fireostendere/EasyEDA_conv
pip install .\EasyEDA_conv
easyeda-conv doctor
mkdir demo\altium, demo\eagle, demo\.opencode    # 在仓库之外：仓库里写着答案
copy EasyEDA_conv\cases\altium-pdb\PDB_* demo\altium
copy EasyEDA_conv\cases\eagle-prudaq\daq-* demo\eagle
copy EasyEDA_conv\cases\agent\daq-beaglebone.epro2 demo
copy -Recurse EasyEDA_conv\skills demo\.opencode
Set-Content demo\opencode.json '{"model": "opencode/deepseek-v4.1-flash-free"}'
cd demo
opencode
```

在 OpenCode 中输入任务一的话，等它回答完，再输入任务二的话。不要用 `opencode run`：它会在后台转换结束之前退出。换一家厂商时只改 `opencode.json` 里的 `model`。

## 结果

- 厂商和模型：DeepSeek，`opencode/deepseek-v4.1-flash-free`，在 OpenCode 中显示为 DeepSeek V4.1 Flash 1214 Free。不需要登录，费用 0。
- 环境：Windows 11，OpenCode 2.2.5（空白配置，没有其他 Skill、MCP 或规则），嘉立创EDA专业版 4.1.140，KiCad 11.0.0-rc1。
- 作品版本：easyeda-conv 0.1.0。第 1–3 次用 `f526aac`；第 4 次的程序相同，只有 Skill 多了 PowerShell 的写法。

| 次 | 日期 | Shell | 任务一 | 任务二 |
|---|---|---|---|---|
| 1 | 2026-12-27 | PowerShell 5.1 | 正确 | 正确 |
| 2 | 2026-12-27 | PowerShell 5.1 | 正确 | 正确 |
| 3 | 2026-12-27 | Git Bash | 正确，约 2 分钟 | 正确，约 1 分钟 |
| 4 | 2026-12-28 | PowerShell 5.1，按上面的步骤 | 正确 | 正确 |

第 3 次的[完整对话](deepseek-v4.1-flash.md)。

在 PowerShell 中，第 1 次的退出码 3 传回时变成了 1，第 2 次报告里的中文读成了乱码；两次的结论仍然正确。Skill 因此加入了 PowerShell 的写法，第 4 次两处都正常。
