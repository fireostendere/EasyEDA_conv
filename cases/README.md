# 验收案例

每个案例像用户一样运行 `easyeda-conv` 命令，并检查退出码、报告和生成的文件是否符合预期。

```
python cases/run.py                    # 全部案例
python cases/run.py altium broken      # 只运行其中几个
python cases/run.py --projects         # projects.json 中的公开工程，按固定 commit 下载并核对 sha256
python cases/run.py --projects PADS    # 其中一种来源格式（ODB++ 等），或按名称选择
python cases/run.py --projects --own   # 同时检查编辑器自带导入功能对同一工程的结果
```

运行前先安装（见[首页](../README.md)）并执行 `easyeda-conv doctor`。结果写入 `cases/out/`；全部符合预期时退出码为 0。

| 案例 | 输入 | 命令 | 预期结果 |
|---|---|---|---|
| `kicad` | KiCad 四层板，原理图 + PCB：[mikoto](https://github.com/zhiayang/mikoto) | `--out mikoto.eprj3` | 退出码 0；12 层全部一致；DRC 0 错误 |
| `altium` | Altium 工程，原理图 + PCB：[WUTE_PDB](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS) | `--out pdb.eprj3` | 退出码 0；12 层全部一致；DRC 0 错误 |
| `eagle` | Eagle 四层板，原理图 + PCB：[prudaq](https://github.com/google/prudaq) | `--out prudaq.epro2` | 退出码 0；12 层全部一致 |
| `odb` | Altium Designer 导出的 ODB++，四层板，带盲孔和埋孔：[wolv](https://github.com/wolvwatch/wolv) | `--out wolv.eprj2` | 退出码 0；16 层（含各组钻孔）全部一致；DRC 0 错误 |
| `broken` 异常 | 从中间截断的 Eagle 文件 | `--out broken.epro2` | 退出码 2；说明原因；不生成任何文件 |
| `moved` 异常 | `eagle` 案例的结果，其中一条走线被移动 0.1 mm | `--check prudaq-moved.epro2` | 退出码 3；指出 F.Cu 层和这条走线 |
| `imported` 异常 | 编辑器自带导入得到的 KiCad 示例 `ecc83-pp` | `--check ecc83-own.epro2` | 退出码 3；指出原理图上电源与 GND 短接 |
| `back` | `kicad` 案例的结果 | `--out back/` | 退出码 0；得到的 KiCad 工程与嘉立创EDA工程一致 |

输入文件来自公开仓库，按原样保存，许可证为 Apache-2.0 或 MIT，放在各自的文件夹中：

| 文件夹 | 仓库 | commit |
|---|---|---|
| `kicad-mikoto` | zhiayang/mikoto | `86318f6c69495b8308354b6393d85229177b26ae` |
| `altium-pdb` | Caler10/WUTE_PDB_STM32F407_FreeRTOS，`Hardware/PDB_V1.0/Projects/PDB_V1.0_MultiBoard/PDB_V1.0_Core` | `879fbd1505edb9abd8a5fdd96d7114b7058813b3` |
| `eagle-prudaq` | google/prudaq，`eagle` | `8ef53f45aab16a095edc50d1e144e191d13303c1` |
| `odb-wolv` | wolvwatch/wolv，`Hardware/SmartWatch/output/ODB` | `818b1b9c7944c09158579de924da8713d8dc9c17` |

`imported` 使用 KiCad 自带的示例工程；如果安装 KiCad 时没有选择示例，该案例会跳过。

AI 助手用同一批工程完成两个任务的运行记录：[agent](agent/README.md)。
