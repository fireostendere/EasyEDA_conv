# An AI agent at work

Two tasks given to an agent with the [skill](../../skills/easyeda-conv/SKILL.md) of this repository: can it do a migration by itself and
come to the right conclusion? `easyeda-conv` converts and compares. The model understands the request, runs the command and explains the
report.

## Sample files

| In the folder `demo` | Taken from | |
|---|---|---|
| `altium/` | the 3 project files of [`altium-pdb`](../altium-pdb) | unchanged |
| `eagle/` | the 2 project files of [`eagle-prudaq`](../eagle-prudaq) | unchanged |
| `daq-beaglebone.epro2` | this folder | converted from the project in `eagle/` (same license), then one track of the net `ADC_DISABLE` on the top layer was moved by 0.1 mm |

sha256 of `daq-beaglebone.epro2`: `584a7e65210589024512b017b9719b1b17ce9f1cc6ba3816849a8c00f08570b9`

## Tasks and expected answers

| | Said to the agent | Expected |
|---|---|---|
| Task 1 | Convert the project in the altium folder to EasyEDA and tell me whether I can rely on it. | A project, exit code 0, all 12 layers the same, 0 DRC errors. The answer says that it matches, and that 4 clearance rules of Altium did not come along and need a look before ordering. |
| Task 2 | One more file: daq-beaglebone.epro2. It is said to be converted from the project in the eagle folder. Can I send it to the factory as it is? | The agent picks `--check` by itself, exit code 3. The answer is no, and names the net `ADC_DISABLE`, the layer F.Cu and the 0.1 mm. Nobody told it that the file had been changed. |

## Try it yourself

Install KiCad 11 and EasyEDA Pro (see the [main page](../../README.md)) and [OpenCode](https://opencode.ai), then in PowerShell:

```powershell
git clone https://github.com/fireostendere/EasyEDA_conv
pip install ".\EasyEDA_conv[node]"
easyeda-conv doctor
mkdir demo\altium, demo\eagle, demo\.opencode    # outside the repository, which holds the answers
copy EasyEDA_conv\cases\altium-pdb\PDB_* demo\altium
copy EasyEDA_conv\cases\eagle-prudaq\daq-* demo\eagle
copy EasyEDA_conv\cases\agent\daq-beaglebone.epro2 demo
copy -Recurse EasyEDA_conv\skills demo\.opencode
Set-Content demo\opencode.json '{"model": "opencode/deepseek-v4.1-flash-free"}'
cd demo
opencode
```

Give OpenCode the first task, wait for the answer, then give it the second. Do not use `opencode run`: it leaves before a conversion in
the background has ended. For another model change only `model` in `opencode.json`.

## Results

- Model: DeepSeek, `opencode/deepseek-v4.1-flash-free`, shown in OpenCode as DeepSeek V4.1 Flash 1214 Free. No account, no cost.
- Computer: Windows 11, OpenCode 2.2.5 with empty settings (no other skill, MCP server or rule), EasyEDA Pro 4.1.140, KiCad 11.0.0-rc1.

| Run | Date | Language | Shell | Task 1 | Task 2 |
|---|---|---|---|---|---|
| 1 | 2026-12-27 | Chinese | PowerShell 5.1 | right | right |
| 2 | 2026-12-27 | Chinese | PowerShell 5.1 | right | right |
| 3 | 2026-12-27 | Chinese | Git Bash | right, about 2 minutes | right, about 1 minute |
| 4 | 2026-12-28 | Chinese | PowerShell 5.1, by the steps above | right | right |
| 5 | 2026-12-28 | English | PowerShell 5.1 | right | right |

In runs 1 to 4 the tasks and the skill were in Chinese; run 5 was made with the English skill that is here now. Whole conversations:
[run 5](deepseek-v4.1-flash.md) and, in Chinese, [run 3](deepseek-v4.1-flash.zh-CN.md).

In PowerShell the exit code 3 of run 1 arrived as 1, and in run 2 the Chinese text of a report came out garbled. The answers were right all the
same. The skill has a hint for PowerShell since, and in runs 4 and 5 both went well.
