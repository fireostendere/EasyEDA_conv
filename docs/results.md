# 公开工程实测结果 / Results on public projects

2026-12-26，easyeda-conv `949c882`，嘉立创EDA专业版 4.1.128，KiCad 10.0.9 和 11.0.0-rc1。每个工程的仓库、commit 和 sha256 都在 [`cases/projects.json`](../cases/projects.json) 中，可以重跑：

```
python cases/run.py --projects --own
```

每一行来自同一条命令：转换、读回比对、两套 EDA 的 Gerber 逐层对比（容差 0.02 mm）、编辑器 DRC。175 个工程中 171 个完成转换，1864 层中 1864 层一致；2 个没有可比的层（只有原理图，或没有板框和焊盘）。铺铜和文字不参与逐层对比。

`odb-quench_fmc_dac` 用 `a38bd4c` 重测。在 `949c882` 中它的底层铜少了一块（退出码 3）：这块铜皮里有一个孔在取整后只剩两个角，编辑器会把这样的整块铜皮从 Gerber 中省略。其余工程里没有这样的孔，所以没有重测。

*Every row comes from one command: conversion, comparison after reading back, the Gerber files of both programs layer by layer (0.02 mm), and the editor's DRC. 171 of 175 projects convert, 1864 of 1864 layers agree; 2 have no layers to compare: sheets alone, or a board without an outline and pads. Poured copper and texts are left out of the layers.*

*`odb-quench_fmc_dac` was measured again with `a38bd4c`. In `949c882` its bottom layer lacked an area of copper (exit code 3): rounding had left two corners of a hole in it, and the editor leaves such an area out of its Gerber files. No other project here has such a hole, so the others were not repeated.*

## 按来源 / By format

| 来源 / from | 工程 / projects | 已转换 / converted | 每层一致，在可比的工程中 / every layer the same, of those with layers to compare | 有网络仅迁移后断开 / with a net open only here | 自带导入：全部一致 / own import: nothing differs |
| --- | --- | --- | --- | --- | --- |
| KiCad | 18 | 18 | 18/18 | 0 | 0/18 |
| Altium | 25 | 25 | 25/25 | 0 | 0/25 |
| Eagle | 28 | 28 | 28/28 | 0 | 0/28 |
| PADS | 6 | 6 | 6/6 | 0 | – |
| Allegro | 6 | 6 | 6/6 | 1 | – |
| DipTrace | 4 | 3 | 3/3 | 0 | – |
| Sprint-Layout | 6 | 6 | 6/6 | 0 | – |
| gEDA | 3 | 3 | 3/3 | 0 | – |
| Eagle 5 | 3 | 3 | 3/3 | 0 | – |
| Protel Autotrax | 2 | 2 | 2/2 | 0 | – |
| Fabmaster | 1 | 1 | 1/1 | 0 | – |
| P-CAD | 1 | 1 | – | 0 | – |
| CADSTAR | 2 | 2 | 2/2 | 0 | – |
| OrCAD | 1 | 1 | – | 0 | – |
| ODB++ | 69 | 66 | 66/66 | 0 | – |
| 合计 / all | 175 | 171 | 169/169 | 1 | 0/71 |


## 未转换 / Not converted

- `re-arm_pub`：EasyEDA's own netlist differs on 20 pins (pin: source, EasyEDA): C1.2: 'Net-(U1A-~OE~)', 'GND'; C2.2: 'Net-(C2-MINUS)', 'GND'; C24.2: None, 'U5_1'; C3.2: 'Net-(C2-MINUS)', 'GND'; C8.1: None, 'Net-(A1-A)'; JP1.2: None, 'F1_2'; L5.1: None, 'Net-(D3-K)'; R1.1: 'Net-(U1A-~OE~)', 'GND'。该工程自己的 PCB 上，这里列出的引脚的网络与嘉立创EDA读到的相同：KiCad 11 的 DipTrace 原理图导入器丢失了一部分连接，所以没有输出文件。 / *On the project's own board the pins named here have the nets that EasyEDA finds: KiCad 11's importer of DipTrace sheets loses some connections, and no file is written.*
- `odb-supercon_2022`：Expansion.tgz has no nets and no parts (eda/data): it is a drawing for the factory, not a design
- `odb-motor_control_board`：Motor.tgz has no copper layers: whoever exported it left them out
- `odb-usb_oscope_stm32_h7232zg`：USB_Oscilloscope.tgz has no copper layers: whoever exported it left them out

## 有层不一致 / Layers that differ

- 无

## 仅迁移后断开的网络 / Nets open only after the move

- `BeagleBone-AI`：GND_EARTH, TYPEC_VBUS, VDD_1V8, VDD_3V3, VDD_GPU

## ODB++：未见过的文件 / Jobs seen for the first time

版本 `817d7cc` 冻结后，第一次运行 38 个从未打开过的公开 ODB++：

| | 首次运行 | 修正后（`949c882`） |
|---|---|---|
| 全部层一致 | 29 | 35 |
| 有层不一致 | 5 | 0 |
| 拒绝 | 4 | 3 |

首次运行发现的问题：只在底层有焊盘的孔被写到两面；与孔一样大的焊盘多出 0.005 mm 的环；边缘半孔的阻焊开窗伸出板外；孔很多的大面积丝印被误判为不同。剩下的 3 个没有可转换的内容：两个导出时没有铜层，一个不是 ODB++。有许可证的 20 个已加入下表。

*After freezing `817d7cc`, 38 public ODB++ jobs never opened before were run once: 29 the same on every layer, 5 with a layer that differs, 4 refused. The faults were mended since; in `949c882` all 35 that hold copper agree; the 3 refused now hold nothing to convert: two were exported without copper, one is no ODB++.*

## ODB++ 读取器与 Altium 自己的 Gerber / The ODB++ reader against Altium's own Gerber files

ODB++ 由本工具自己读取，所以另外用原厂文件核对：126 个公开仓库在 ODB++ 旁边附有 Altium 导出的 Gerber，其中 103 个可以比较。45 个全部层一致，55 个至少有一层不同，2 个没有比完，1 个被拒绝。不同的原因只抽查过，没有逐个证明：Gerber 与 ODB++ 来自不同版本的 PCB；Gerber 带有图框；ODB++ 缺少未连接内层的焊盘，而 Gerber 有；八角焊盘的切角和热焊盘的端头两种格式本来就不同。

*ODB++ is read by this tool itself, so the reader was held against the Gerber files Altium wrote beside 126 public jobs. 103 can be compared: 45 agree on every layer, 55 differ in at least one, 2 did not finish, 1 was refused. The reasons were looked into in samples, not one by one: files of another revision, frames in the Gerber files, inner lands that the job lacks, corners of octagons and thermals that the two formats draw differently.*


## 转回 KiCad / The way back

84 个转换得到的 `.eprj2` 再用 `easyeda-conv 工程.eprj2 --out 文件夹` 转成 KiCad 工程（easyeda-conv `579369f`）：83 个读回后与嘉立创EDA工程逐项一致，并且没有新断开的网络。其余 1 个：

*84 of the converted `.eprj2` projects were turned into KiCad projects by `easyeda-conv project.eprj2 --out folder`: 83 read back equal in every item and have no net that is open only there. The other 1:*

- `KindaM3h-24`: DIFFERS connections: joined in the source, open here by the DRC: GND, VPLL19, VREFO

## 逐个工程 / Each project

“KiCad 在源工程中发现”是 KiCad 对源工程的同类检查：这些问题迁移前就有。KiCad 每类最多列出 199 或 499 个，此时标 “+”。

| 工程 / project | 来源 / from | Gerber 层一致 / layers the same | 仅迁移后断开 / open only here | DRC | KiCad 在源工程中发现 / KiCad finds in the source | 自带导入：层一致，错误引脚 / own import: layers, pins on a wrong net |
| --- | --- | --- | --- | --- | --- | --- |
| [OpenLightingProject/rp2040-dmxsun](https://github.com/OpenLightingProject/rp2040-dmxsun/tree/f3b1749c982da85770dc9a11eada035404edc25d) `rp2040-dmxsun-00` | KiCad | 10/10 | 0 | 0 |  | 8/10, 0 pins |
| [OpenLightingProject/rp2040-dmxsun](https://github.com/OpenLightingProject/rp2040-dmxsun/tree/f3b1749c982da85770dc9a11eada035404edc25d) `rp2040-dmxsun-01` | KiCad | 10/10 | 0 | 8 | hole_clearance 4 | 9/10, 0 pins |
| [OpenLightingProject/rp2040-dmxsun](https://github.com/OpenLightingProject/rp2040-dmxsun/tree/f3b1749c982da85770dc9a11eada035404edc25d) `rp2040-dmxsun-02` | KiCad | 10/10 | 0 | 16 | hole_clearance 8 | 9/10, 0 pins |
| [Miceuz/rs485-moist-sensor](https://github.com/Miceuz/rs485-moist-sensor/tree/8cba0cd29e35b25de832e92b6521192ec9c6ec69) `rs485-moist-se-03` | KiCad | 12/12 | 0 | 1 | clearance 220 | 11/12, 0 pins |
| [GuitarML/FunBox](https://github.com/GuitarML/FunBox/tree/c0409dde8e381027688f3cc212951c605247a18f) `FunBox-04` | KiCad | 10/10 | 0 | 1 |  | 10/10, 20 pins |
| [GuitarML/FunBox](https://github.com/GuitarML/FunBox/tree/c0409dde8e381027688f3cc212951c605247a18f) `FunBox-05` | KiCad | 10/10 | 0 | 1 |  | 10/10, 26 pins |
| [GuitarML/FunBox](https://github.com/GuitarML/FunBox/tree/c0409dde8e381027688f3cc212951c605247a18f) `FunBox-06` | KiCad | 10/10 | 0 | 1 |  | 10/10, 23 pins |
| [zhiayang/mikoto](https://github.com/zhiayang/mikoto/tree/86318f6c69495b8308354b6393d85229177b26ae) `mikoto-07` | KiCad | 12/12 | 0 | 0 |  | 7/12, 28 pins |
| [zhiayang/mikoto](https://github.com/zhiayang/mikoto/tree/86318f6c69495b8308354b6393d85229177b26ae) `mikoto-08` | KiCad | 10/10 | 0 | 0 |  | 10/10, 0 pins |
| [portlandhodl/nyan-keys-hardware](https://github.com/portlandhodl/nyan-keys-hardware/tree/5a2db5bb63597fcd9e9882b24104364cc11321c0) `nyan-keys-hard-09` | KiCad | 10/10 | 0 | 9 | clearance 2, copper_edge_clearance 2 | 5/10, 0 pins |
| [Ottercast/OtterCastAudioV2](https://github.com/Ottercast/OtterCastAudioV2/tree/199395d7249aaf12432e42bff828dd665546d6a4) `OtterCastAudio-10` | KiCad | 12/12 | 0 | 224 | hole_clearance 199+, clearance 2 | 5/12, 0 pins |
| [duckyb/urchin](https://github.com/duckyb/urchin/tree/02b1ab1315f3560f637eeaa8f375541f4fa621b9) `urchin-11` | KiCad | 10/10 | 0 | 0 |  | 2/10, 0 pins |
| [maelh/radio-frequency-prototype-boards](https://github.com/maelh/radio-frequency-prototype-boards/tree/9814f4fe23854bb84d5c0a55540f08d1cc16084b) `radio-frequenc-12` | KiCad | 10/10 | 0 | 0 |  | 6/10, 5 pins |
| [maelh/radio-frequency-prototype-boards](https://github.com/maelh/radio-frequency-prototype-boards/tree/9814f4fe23854bb84d5c0a55540f08d1cc16084b) `radio-frequenc-13` | KiCad | 10/10 | 0 | 0 |  | 7/10, 15 pins |
| [lynchaj/nhyodyne](https://github.com/lynchaj/nhyodyne/tree/03a4c316364b7da84be33c25b3a643fd01855bf1) `nhyodyne-14` | KiCad | 10/10 | 0 | 0 |  | 10/10, 47 pins |
| [lynchaj/nhyodyne](https://github.com/lynchaj/nhyodyne/tree/03a4c316364b7da84be33c25b3a643fd01855bf1) `nhyodyne-15` | KiCad | 10/10 | 0 | 0 |  | 5/10, 61 pins |
| [lynchaj/nhyodyne](https://github.com/lynchaj/nhyodyne/tree/03a4c316364b7da84be33c25b3a643fd01855bf1) `nhyodyne-16` | KiCad | 10/10 | 0 | 1 |  | 5/10, 63 pins |
| [RemiFM/USB-LiDAR-VL53L9](https://github.com/RemiFM/USB-LiDAR-VL53L9/tree/ba859fc2532783c2bff23a17267c933cf14fe245) `USB-LiDAR-VL53-17` | KiCad | 14/14 | 0 | 0 |  | 11/14, 60 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-00` | Altium | 12/12 | 0 | 0 |  | 6/12, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-01` | Altium | 12/12 | 0 | 2 | clearance 8 | 8/12, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-02` | Altium | 12/12 | 0 | 0 |  | 9/12, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-03` | Altium | 10/10 | 0 | 255 | clearance 32, 53 nets open | 7/10, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-04` | Altium | 12/12 | 0 | 0 |  | 6/12, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-05` | Altium | 10/10 | 0 | 0 |  | 9/10, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-06` | Altium | 10/10 | 0 | 0 |  | 6/10, 0 pins |
| [uwrobotics/MarsRoverHardware](https://github.com/uwrobotics/MarsRoverHardware/tree/602b52c1fb2bbb91b9ad74089614d83a8d2abd92) `uwrobotics-07` | Altium | 10/10 | 0 | 0 |  | 8/10, 0 pins |
| [jarpoole/etherweasel](https://github.com/jarpoole/etherweasel/tree/f83feef571c47833ffd66636bc601480baa3fb47) `jarpoole-08` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-09` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-10` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-11` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-12` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-13` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-14` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-15` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [qfsae/pcb](https://github.com/qfsae/pcb/tree/5ab9b30c747ebd20fe6e3dd880ba6c6d596ce8dd) `qfsae-16` | Altium | 10/10 | 0 | 8 | 3 nets open | 7/10, 0 pins |
| [SummerFalls/PCB_BusinessCard](https://github.com/SummerFalls/PCB_BusinessCard/tree/12ee6186787c59f6909df0058a27c5ce5f27c499) `SummerFalls-17` | Altium | 10/10 | 0 | 28 | clearance 144, shorting_items 46, copper_edge_clearance 28 | 9/10, 0 pins |
| [Caler10/WUTE_PDB_STM32F407_FreeRTOS](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS/tree/879fbd1505edb9abd8a5fdd96d7114b7058813b3) `Caler10-18` | Altium | 12/12 | 0 | 0 |  | 8/12, 0 pins |
| [Caler10/WUTE_PDB_STM32F407_FreeRTOS](https://github.com/Caler10/WUTE_PDB_STM32F407_FreeRTOS/tree/879fbd1505edb9abd8a5fdd96d7114b7058813b3) `Caler10-19` | Altium | 12/12 | 0 | 0 |  | 8/12, 0 pins |
| [shiva16/Altiumeeg](https://github.com/shiva16/Altiumeeg/tree/89279762670ff990aaa0c54d7ae50ba69b57531f) `shiva16-20` | Altium | 12/12 | 0 | 105 | diff_pair_gap_out_of_range 39, clearance 4, copper_edge_clearance 2 | 9/12, 46 pins |
| [anavsgmbh/M2_Mosaic-G5_Smart](https://github.com/anavsgmbh/M2_Mosaic-G5_Smart/tree/1e3ef968de84dd39b8b764d7904d0864b34dbdbb) `anavsgmbh-21` | Altium | 12/12 | 0 | 0 |  | 10/12, 0 pins |
| [hekkelek/amiga-keyboard](https://github.com/hekkelek/amiga-keyboard/tree/d93adb2fbdea06e05b55b8d8fa3e5f1ad2bb2a8c) `hekkelek-22` | Altium | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [shuai132/BalanceCar](https://github.com/shuai132/BalanceCar/tree/b75e4647505b996401e03f0019edea2df4610411) `shuai132-23` | Altium | 10/10 | 0 | 1 | copper_edge_clearance 13 | 8/10, 0 pins |
| [KindaM3h/SpaceVNXDaughterBoard](https://github.com/KindaM3h/SpaceVNXDaughterBoard/tree/83770933ab1bc1235d23ba9cd2b917af31e29b3b) `KindaM3h-24` | Altium | 12/12 | 0 | 241 | clearance 11, copper_edge_clearance 2, 84 nets open | 7/12, 0 pins |
| [ZakKemble/NWatch](https://github.com/ZakKemble/NWatch/tree/4d61032eae86d83e7818ea4b1da3312a0ffe8a91) `ZakKemble-00` | Eagle | 10/10 | 0 | 6 | clearance 3, copper_edge_clearance 2 | 2/10, 0 pins |
| [particle-iot/core](https://github.com/particle-iot/core/tree/c65d36c29a4e9d681325aa0d36ed2661aec2b8f2) `particle-iot-01` | Eagle | 12/12 | 0 | 27 | clearance 26, shorting_items 9, copper_edge_clearance 1 | 3/12, 7 pins |
| [NPoole/BeanCounter](https://github.com/NPoole/BeanCounter/tree/599a017a4d25bdc8abd91dbb9ce28585dac7db7b) `NPoole-02` | Eagle | 10/10 | 0 | 66 | copper_edge_clearance 17, clearance 4, hole_clearance 1, 17 nets open | 3/10, 0 pins |
| [bluerobotics/BlueESC](https://github.com/bluerobotics/BlueESC/tree/694718b465918f4eed2c7554859a6c5d16ba5e4a) `bluerobotics-03` | Eagle | 10/10 | 0 | 1 | copper_edge_clearance 12 | 8/10, 29 pins |
| [connornishijima/Lixie-hardware](https://github.com/connornishijima/Lixie-hardware/tree/9b36809debc1a45688a22708f9fc9fc2d62d6291) `connornishij-04` | Eagle | 10/10 | 0 | 0 |  | 4/10, 0 pins |
| [google/prudaq](https://github.com/google/prudaq/tree/8ef53f45aab16a095edc50d1e144e191d13303c1) `google-05` | Eagle | 12/12 | 0 | 0 |  | 5/12, 25 pins |
| [richardhawthorn/piZero-Hub](https://github.com/richardhawthorn/piZero-Hub/tree/381da7cf35d79b2865b9d0b3192a8daa09512837) `richardhawth-06` | Eagle | 10/10 | 0 | 8 | shorting_items 8, clearance 2 | 5/10, 0 pins |
| [CoretechR/Chronio](https://github.com/CoretechR/Chronio/tree/8fdf21e8fdd0711b688d8d25cdaad6f7c7ebaf1c) `CoretechR-07` | Eagle | 10/10 | 0 | 0 |  | 4/10, 0 pins |
| [kairyu/kimera](https://github.com/kairyu/kimera/tree/178ba00ad0e401112362f7ac647d51cdc19ef91f) `kairyu-08` | Eagle | 10/10 | 0 | 1 | copper_edge_clearance 105 | 9/10, 5 pins |
| [technoblogy/tiny-lisp-computer](https://github.com/technoblogy/tiny-lisp-computer/tree/e67fc23e863930f691a6140dedca76b3cb53e701) `technoblogy-09` | Eagle | 10/10 | 0 | 0 |  | 5/10, 23 pins |
| [femtoduino/femto-usb](https://github.com/femtoduino/femto-usb/tree/3b0757e438f7e71c113634b8b79e3e4c98cc137e) `femtoduino-10` | Eagle | 12/12 | 0 | 8 | copper_edge_clearance 8, clearance 2 | no project |
| [JohnSL/FSR_Endstop](https://github.com/JohnSL/FSR_Endstop/tree/560a1824bd52474fb0c1c23de8d44697974e9371) `JohnSL-11` | Eagle | 10/10 | 0 | 0 |  | no project |
| [Aurelio92/GCPlus](https://github.com/Aurelio92/GCPlus/tree/d3b725847b47b4e5952bcf6e23337831e7c76ad3) `Aurelio92-12` | Eagle | 10/10 | 0 | 3 | copper_edge_clearance 3 | 8/10, 0 pins |
| [rutian/MyPart](https://github.com/rutian/MyPart/tree/e200e43d9d5333a89f6b410100058b9a10ca9d6e) `rutian-13` | Eagle | 10/10 | 0 | 10 | copper_edge_clearance 6, clearance 2, 1 nets open | no project |
| [fmeschia/esr-meter](https://github.com/fmeschia/esr-meter/tree/afedd5cec1b021b79fa39e76b478b6f3a36b98d0) `fmeschia-14` | Eagle | 10/10 | 0 | 3 | shorting_items 1 | 5/10, 9 pins |
| [Integreight/1Sheeld-Schematics-and-Board](https://github.com/Integreight/1Sheeld-Schematics-and-Board/tree/35d8bb03ef56c4e5d7f4ab3055f4d80203693375) `Integreight-15` | Eagle | 10/10 | 0 | 0 |  | 3/10, 0 pins |
| [hborisov/switcher_pcb](https://github.com/hborisov/switcher_pcb/tree/b606594d5790065aa48c8e63c419307a8642f1d8) `hborisov-16` | Eagle | 10/10 | 0 | 165 | clearance 82, copper_edge_clearance 24 | no project |
| [dergraaf/loa](https://github.com/dergraaf/loa/tree/b5394c219a91c0c769ffb5c5df2d870ae2b13207) `dergraaf-17` | Eagle | 10/10 | 0 | 3 | clearance 3 | no project |
| [jaw0/minicopter](https://github.com/jaw0/minicopter/tree/9946c634d07a30f386b0d1b6a1683523cddc8760) `jaw0-18` | Eagle | 12/12 | 0 | 4 | copper_edge_clearance 6, 1 nets open | 8/12, 37 pins |
| [StrawsonDesign/Robotics_Cape_Documentation](https://github.com/StrawsonDesign/Robotics_Cape_Documentation/tree/1b0c97a89bee47503ddd4778339fb29d5bcdfbe9) `StrawsonDesi-19` | Eagle | 10/10 | 0 | 129 | clearance 81, copper_edge_clearance 16, shorting_items 3, 1 nets open | no project |
| [acrobotic/Ai_Hub_USB](https://github.com/acrobotic/Ai_Hub_USB/tree/5a2e464456f8d0dc0958221d7ca2243ff5978c0d) `acrobotic-20` | Eagle | 10/10 | 0 | 0 |  | 5/10, 0 pins |
| [jadonk/beaglebone-black-wireless](https://github.com/jadonk/beaglebone-black-wireless/tree/99533ffc244bae6a579e2064a43dfab9b6fb3c55) `jadonk-21` | Eagle | 14/14 | 0 | 106 | shorting_items 28, copper_edge_clearance 8, clearance 6, 5 nets open | 2/14, 0 pins |
| [vsergeev/teatimer](https://github.com/vsergeev/teatimer/tree/e6a0b1c896f7879410264a9637d7b6db468bcb12) `vsergeev-22` | Eagle | 10/10 | 0 | 0 |  | 3/10, 0 pins |
| [hackmeopen/Vectr](https://github.com/hackmeopen/Vectr/tree/f99509512d5efad83c434e8bb0b87da5a4f5fa3b) `hackmeopen-23` | Eagle | 12/12 | 0 | 41 | clearance 28, 1 nets open | 4/12, 3 pins |
| [ataradov/logic](https://github.com/ataradov/logic/tree/d7f320c41c757c8d90cfa9c75ba05ea2672cc3d4) `ataradov-24` | Eagle | 10/10 | 0 | 0 |  | 5/10, 0 pins |
| [NationalAssociationOfRealtors/IndoorAirQualitySensor](https://github.com/NationalAssociationOfRealtors/IndoorAirQualitySensor/tree/ed460f9b4a231e33a154398309e8eb3142f79d31) `NationalAsso-25` | Eagle | 10/10 | 0 | 59 | copper_edge_clearance 34, clearance 24, shorting_items 3 | 2/10, 7 pins |
| [fhunleth/elixirbot](https://github.com/fhunleth/elixirbot/tree/270bfd56e179edbb57a9e0e7a72d53fba4045f64) `fhunleth-26` | Eagle | 10/10 | 0 | 0 |  | 5/10, 0 pins |
| [pdp7/TeensyEpaperShield](https://github.com/pdp7/TeensyEpaperShield/tree/0dde6c5fa4a3b8503221c206055685c0f1f07e1a) `pdp7-27` | Eagle | 10/10 | 0 | 0 |  | 7/10, 0 pins |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `ClaySight_MK1` | PADS | 10/10 | 0 | 4 | 2 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `Dexter_MotorCtrl` | PADS | 16/16 | 0 | 259 | clearance 499+, hole_clearance 199+, copper_edge_clearance 4, 16 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `Ems4_Rev2` | PADS | 14/14 | 0 | 136 | clearance 499+, hole_clearance 199+, shorting_items 102, copper_edge_clearance 4, 1 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `LCORE_4` | PADS | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `MAIS_FC` | PADS | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `MC2_PLUS_REV1` | PADS | 16/16 | 0 | 956 | clearance 28, copper_edge_clearance 4, hole_clearance 3, 199 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `BeagleBone-AI` | Allegro | 20/20 | 5 | 35270 | clearance 499+, hole_clearance 199+, shorting_items 16, copper_edge_clearance 2 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `CutiePi_V2_3` | Allegro | 14/14 | 0 | 25 | copper_edge_clearance 7, hole_clearance 4 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `motor_encoder_brd` | Allegro | 10/10 | 0 | 11 | clearance 16, hole_clearance 3, copper_edge_clearance 2 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `MIPI_Camera_Sub` | Allegro | 12/12 | 0 | 1 | copper_edge_clearance 2 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `mainBoard` | Allegro | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `fpc_interposer` | Allegro | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `keyboard` | DipTrace | 10/10 | 0 | 5 | shorting_items 1, 2 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `project4` | DipTrace | 10/10 | 0 | 29 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `re-arm_pub` | DipTrace | ✗ EasyEDA's own netlist differs on 20 pins (pin: source, EasyEDA): C1.2: 'Net-(U1A-~OE~)', 'GND'; C2.2: … |  |  |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `z80_board` | DipTrace | 10/10 | 0 | 845 | shorting_items 89, clearance 24, copper_edge_clearance 2, 8 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `smalldualrgb-withmask` | Sprint-Layout | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `gpio2nesc` | Sprint-Layout | 10/10 | 0 | 21 | clearance 290, shorting_items 105, 1 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `pcb100x40_v5` | Sprint-Layout | 10/10 | 0 | 173 | clearance 212, shorting_items 199+, copper_edge_clearance 11, 1 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `mdb-master-rev2a` | Sprint-Layout | 10/10 | 0 | 88 | clearance 499+, shorting_items 199+, 1 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `karpaty-rx-pcb6-mainboard-orig` | Sprint-Layout | 10/10 | 0 | 12 | shorting_items 199+, clearance 45, copper_edge_clearance 15, hole_clearance 9 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `mmjoy2-74hc165` | Sprint-Layout | 10/10 | 0 | 6 | shorting_items 62, clearance 19, copper_edge_clearance 3 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `goodfet50` | gEDA | 16/16 | 0 | 201 | clearance 91, copper_edge_clearance 15, 23 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `powermeter` | gEDA | 12/12 | 0 | 360 | clearance 56, copper_edge_clearance 37, shorting_items 22, 24 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `scsi2sd` | gEDA | 16/16 | 0 | 1000 | clearance 331, shorting_items 14, copper_edge_clearance 9, 84 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `blink1_b1a` | Eagle 5 | 14/14 | 0 | 7 | copper_edge_clearance 12, clearance 3 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `boomchak` | Eagle 5 | 10/10 | 0 | 99 | clearance 12, copper_edge_clearance 2, 23 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `turnemoff` | Eagle 5 | 10/10 | 0 | 72 | clearance 174, shorting_items 122, copper_edge_clearance 6 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `DEMO` | Protel Autotrax | 10/10 | 0 | 17 | clearance 250, shorting_items 5 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `DEMOSMD` | Protel Autotrax | 10/10 | 0 | 1398 | clearance 245, hole_clearance 196, shorting_items 174, 88 nets open |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `cds2f_14066-20316FBRD` | Fabmaster | 12/12 | 0 | 4 | clearance 155 |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `pcad_4layer_glyph_test_ascii` | P-CAD | 没有可比的层 / no layers to compare | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `test2_layer_side` | CADSTAR | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `minimal_route_offset_curved_track` | CADSTAR | 10/10 | 0 | 0 |  |  |
| [KiCad/kicad-source-mirror](https://github.com/KiCad/kicad-source-mirror/tree/0ddb26684c89ade26b0667bcb0920ddc01bd20d7) `RR_MR3610_TRANSMITTER` | OrCAD | 没有可比的层 / no layers to compare | 0 | 1 |  |  |
| [Alexandru730/E-book-reader](https://github.com/Alexandru730/E-book-reader/tree/52e9467b4fd4e4a2fe9bd0787bb2902859760bce) `odb-e-book-reader` | ODB++ · Autodesk Fusion | 10/10 | 0 | 3066 | copper_edge_clearance 17, 1 nets open |  |
| [AmalRajKC/SylionX](https://github.com/AmalRajKC/SylionX/tree/7d152a21fd26b11f43a7651f99b121c0744703a3) `odb-sylionx` | ODB++ · Altium Designer | 12/12 | 0 | 51 | copper_edge_clearance 46, 1 nets open |  |
| [Amaliaaa07/temaTSC](https://github.com/Amaliaaa07/temaTSC/tree/49e98dede9f107662fabf8cd3eda57eb16bcff11) `odb-tematsc` | ODB++ · Autodesk Fusion | 12/12 | 0 | 0 |  |  |
| [Chamodh1994/MultiBoard_Line_Follower](https://github.com/Chamodh1994/MultiBoard_Line_Follower/tree/a79533ad8c1231240ee5650ab5465da97f84c5f7) `odb-multiboard_line_follower` | ODB++ · Altium Designer | 10/10 | 0 | 0 |  |  |
| [Dratopia18/Proiect-TSC](https://github.com/Dratopia18/Proiect-TSC/tree/6eae13cf1470833566f343bcb1cc18fbce1bd766) `odb-proiect-tsc` | ODB++ · Autodesk Fusion | 10/10 | 0 | 93 | hole_clearance 199+, 1 nets open |  |
| [DuPPadotnet/RGB_LED_Ring_Small](https://github.com/DuPPadotnet/RGB_LED_Ring_Small/tree/9cd1ca578fb53ecacbd65e8e456fdf1bd40d0956) `odb-rgb_led_ring_small` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [FixturFab/ODB2kicad](https://github.com/FixturFab/ODB2kicad/tree/ca942186d5e31c358c4cad4ab99bb88761c2f842) `odb-odb2kicad` | ODB++ · KiCad | 10/10 | 0 | 0 |  |  |
| [Flamingo-tech/INA700](https://github.com/Flamingo-tech/INA700/tree/8d2544749707c3eed9bb585af181abe37a52a776) `odb-ina700` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [GauravKharge/SDD_Design](https://github.com/GauravKharge/SDD_Design/tree/2338734c45c45455f91dd4f0defd6e144ea29d76) `odb-sdd_design` | ODB++ · Altium Designer | 10/10 | 0 | 78 | hole_clearance 60, copper_edge_clearance 13, 5 nets open |  |
| [Global-Health-Labs/nPOC-BB](https://github.com/Global-Health-Labs/nPOC-BB/tree/8112b26f877ef13773535167dc8ca942b8a537cc) `odb-npoc-bb` | ODB++ · Altium Designer | 12/12 | 0 | 94 | copper_edge_clearance 13, hole_clearance 3, 1 nets open |  |
| [Hack-a-Day/Vectorscope](https://github.com/Hack-a-Day/Vectorscope/tree/ea5fab24017abf67b1afa3762c5e563fb1956b0f) `odb-vectorscope` | ODB++ · Altium Designer | 10/10 | 0 | 340 | shorting_items 58, clearance 1, tracks_crossing 1, 2 nets open |  |
| [InkRF/W8GVU-Offset-Attenuator](https://github.com/InkRF/W8GVU-Offset-Attenuator/tree/21485050c853bee519507cd0b6c30417f2e879c6) `odb-w8gvu-offset-attenuator` | ODB++ · Altium Designer | 10/10 | 0 | 41 | hole_clearance 8, 1 nets open |  |
| [JuzzBracks/Balloon_Support_Electronics](https://github.com/JuzzBracks/Balloon_Support_Electronics/tree/c9e69e30b5b7942da1b7dd90f33c58a5a189a62f) `odb-balloon_support_electronics` | ODB++ · Autodesk Fusion | 10/10 | 0 | 23 | copper_edge_clearance 17, 3 nets open |  |
| [Nesstle05/Ebook-Reader](https://github.com/Nesstle05/Ebook-Reader/tree/8d6d38af42c04fba03770822b948d69e1fd27d8d) `odb-ebook-reader` | ODB++ · Autodesk Fusion | 10/10 | 0 | 8 | copper_edge_clearance 8 |  |
| [VladM20/ProiectTSC](https://github.com/VladM20/ProiectTSC/tree/72aedb91b7f8aae3009ddd038514ad8df8ba6d5b) `odb-proiecttsc` | ODB++ · Autodesk Fusion | 12/12 | 0 | 2 | copper_edge_clearance 37, shorting_items 6, 1 nets open |  |
| [WSUCptSCapstone-S25-F25/-mda-unity3dapp-](https://github.com/WSUCptSCapstone-S25-F25/-mda-unity3dapp-/tree/2c594f104fa1bc59172e0052dbf220018492e7f6) `odb--mda-unity3dapp-` | ODB++ · Altium Designer | 12/12 | 0 | 4 | 1 nets open |  |
| [XavierAsghar/Low-Cost-EEG](https://github.com/XavierAsghar/Low-Cost-EEG/tree/3730d318a1a3474821c5ae90ad6e19aa3d7bc575) `odb-low-cost-eeg` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [amirmat98/Capacitive-Level-Meter-Sensor](https://github.com/amirmat98/Capacitive-Level-Meter-Sensor/tree/ad7ac4105f8217a9cf84eb9befc3c689885ea948) `odb-capacitive-level-meter-sensor` | ODB++ · Altium Designer | 10/10 | 0 | 92 | 2 nets open |  |
| [andrempmattos/harsh-payload](https://github.com/andrempmattos/harsh-payload/tree/dafb3302cd624e619023a5b517e803944e4cb5b5) `odb-harsh-payload` | ODB++ · Altium Designer | 14/14 | 0 | 0 |  |  |
| [auxren/BuchlaBusBoardPSU](https://github.com/auxren/BuchlaBusBoardPSU/tree/acc3e4cb45c05cd341b9eaba77576b4a64f3c7bd) `odb-buchlabusboardpsu` | ODB++ · Altium Designer | 10/10 | 0 | 126 | copper_edge_clearance 126 |  |
| [auxren/SoundNicer](https://github.com/auxren/SoundNicer/tree/5249981891a4edc59590695bc1b1168eb9eb7664) `odb-soundnicer` | ODB++ · Altium Designer | 10/10 | 0 | 31 | 6 nets open |  |
| [auxren/TripsQuad](https://github.com/auxren/TripsQuad/tree/c0c40c1b12daed5647fa098eb04c67b01eb3968f) `odb-tripsquad` | ODB++ · Altium Designer | 10/10 | 0 | 25 | copper_edge_clearance 2, 1 nets open |  |
| [bantybanty/USB-UART-ISO-CP2102](https://github.com/bantybanty/USB-UART-ISO-CP2102/tree/a1b3c409dede275ab443c0961b5c67f32d76e3e5) `odb-usb-uart-iso-cp2102` | ODB++ · Altium Designer | 10/10 | 0 | 2 | copper_edge_clearance 11, 1 nets open |  |
| [blues/note-hardware](https://github.com/blues/note-hardware/tree/1c67014b33bc4b0536b88b34217d19b18b3a3155) `odb-note-hardware` | ODB++ · Altium Designer | 12/12 | 0 | 88 | copper_edge_clearance 142, shorting_items 8, hole_clearance 4 |  |
| [bootphon/Babylogger](https://github.com/bootphon/Babylogger/tree/d266ad5486e19b8869af21b6dcbb408dd0e0ff56) `odb-babylogger` | ODB++ · Altium Designer | 14/14 | 0 | 55 | hole_clearance 10, copper_edge_clearance 9, 1 nets open |  |
| [colbsa/Electronics-Merit-Badge-Kit](https://github.com/colbsa/Electronics-Merit-Badge-Kit/tree/6b643d32f4a066edee7a3e90ada72ef6a4d5000c) `odb-electronics-merit-badge-kit` | ODB++ · DipTrace | 10/10 | 0 | 0 |  |  |
| [ep-infosec/50_google_x-amber](https://github.com/ep-infosec/50_google_x-amber/tree/8c61ee67c41ce66d47570ee9cf6b28499b7a3da5) `odb-50_google_x-amber` | ODB++ · Altium Designer | 14/14 | 0 | 8 | copper_edge_clearance 12, 3 nets open |  |
| [fontysrobotics/Riley_ARMinor_2022](https://github.com/fontysrobotics/Riley_ARMinor_2022/tree/5a54b79fe8f9fc5f392b4f84e808c6ab266dac6e) `odb-riley_arminor_2022` | ODB++ · Autodesk Fusion | 10/10 | 0 | 0 |  |  |
| [gabruellita/E-book_TSC](https://github.com/gabruellita/E-book_TSC/tree/7f0bb89fdf35dfbda00c6922073028f8155304f0) `odb-e-book_tsc` | ODB++ · Autodesk Fusion | 10/10 | 0 | 10 | shorting_items 7, clearance 1, 1 nets open |  |
| [jcstill/supercon_2022](https://github.com/jcstill/supercon_2022/tree/779fd5992e31658631854ddc64632a4181d84e17) `odb-supercon_2022` | ODB++ · Altium Designer | ✗ Expansion.tgz has no nets and no parts (eda/data): it is a drawing for the factory, not a design |  |  |  |  |
| [jgrobis/HW-0004](https://github.com/jgrobis/HW-0004/tree/44fd96ba3582c72295f5a7af1ff790ba211e94db) `odb-hw-0004` | ODB++ · Xpedition | 10/10 | 0 | 48 | hole_clearance 16, 1 nets open |  |
| [kawasakizx10rr/HydroControllerV5.0](https://github.com/kawasakizx10rr/HydroControllerV5.0/tree/084470be859068e0819f4bb95837924b276d111d) `odb-hydrocontrollerv5.0` | ODB++ · Altium Designer | 12/12 | 0 | 10 | copper_edge_clearance 10, shorting_items 2 |  |
| [luciobaiocchi/heard](https://github.com/luciobaiocchi/heard/tree/26131b3f9f287cdc6eb39a92b75a5e18f8c9a8b5) `odb-heard` | ODB++ · Altium Designer | 12/12 | 0 | 10 | 1 nets open |  |
| [medicalopenworld/IncuNest](https://github.com/medicalopenworld/IncuNest/tree/d124d5900adbe0b31bbeda7e7635407f8c23a8d2) `odb-incunest` | ODB++ · Altium Designer | 12/12 | 0 | 2 | hole_clearance 86, copper_edge_clearance 14, shorting_items 2 |  |
| [michaelchemic/STM32G4-DRV8301-FOC](https://github.com/michaelchemic/STM32G4-DRV8301-FOC/tree/752f895f09e1b421cc71a02ab69b4d7ed259ab68) `odb-stm32g4-drv8301-foc` | ODB++ · Altium Designer | 10/10 | 0 | 21 |  |  |
| [phyx-be/Fri3d_Sweet4x4](https://github.com/phyx-be/Fri3d_Sweet4x4/tree/ae987c0e81a499516592576fa6504b6a8b4f5f50) `odb-fri3d_sweet4x4` | ODB++ · Altium Designer | 10/10 | 0 | 17 | hole_clearance 90, copper_edge_clearance 23, clearance 6, shorting_items 5 |  |
| [phyx-be/LANA_TNY](https://github.com/phyx-be/LANA_TNY/tree/1bb542f872e45977be59d3bdae556055c74c8bfe) `odb-lana_tny` | ODB++ · Altium Designer | 10/10 | 0 | 14 | copper_edge_clearance 37 |  |
| [pichim/Mini_Segway](https://github.com/pichim/Mini_Segway/tree/5d6644408e9b88c26a571b60cf5ab0d8cd584bf1) `odb-mini_segway` | ODB++ · Altium Designer | 12/12 | 0 | 2 | 1 nets open |  |
| [satria-mitra/CASA0022-Water-Scout](https://github.com/satria-mitra/CASA0022-Water-Scout/tree/9dc29b4d0b1d8e72182d38ce6afd9da1c9c11042) `odb-casa0022-water-scout` | ODB++ · Autodesk Fusion | 10/10 | 0 | 20 |  |  |
| [sdrammis/Friedman-Hueske-2020](https://github.com/sdrammis/Friedman-Hueske-2020/tree/16a383aac7697bccc9b7bcb5b394b4961093bd5c) `odb-friedman-hueske-2020` | ODB++ · Altium Designer | 10/10 | 0 | 6 | 1 nets open |  |
| [spacelab-ufsc/daughterboards](https://github.com/spacelab-ufsc/daughterboards/tree/f2b8268eb6401529ba5fe190cf1aaaa260a7ff0c) `odb-daughterboards` | ODB++ · Altium Designer | 10/10 | 0 | 14 | 2 nets open |  |
| [spiricom/Electrosteel_embedded](https://github.com/spiricom/Electrosteel_embedded/tree/a7ea0cd6ae62d5c8d663c7c9a87fb2bb790c8f31) `odb-electrosteel_embedded` | ODB++ · Autodesk Fusion | 12/12 | 0 | 0 |  |  |
| [subutai-attic/liquid-router](https://github.com/subutai-attic/liquid-router/tree/64defac8b8da33e05e30e5c7b7b3699a1ac96c07) `odb-liquid-router` | ODB++ · Altium Designer | 18/18 | 0 | 81 | KiCad did not say, 2 nets open |  |
| [tiqi-group/quench_fmc_dac](https://github.com/tiqi-group/quench_fmc_dac/tree/d1b35176c9bb81cb4e6cb41e24d9134cbbf8e17d) `odb-quench_fmc_dac` | ODB++ · Altium Designer | 16/16 | 0 | 181 | hole_clearance 35, copper_edge_clearance 22, 1 nets open |  |
| [whutddk/MK64F-platform](https://github.com/whutddk/MK64F-platform/tree/e1c621d24e3b92de2cef457410ae4b40ca59c61e) `odb-mk64f-platform` | ODB++ · Cadence Allegro | 12/12 | 0 | 0 |  |  |
| [wolvwatch/wolv](https://github.com/wolvwatch/wolv/tree/818b1b9c7944c09158579de924da8713d8dc9c17) `odb-wolv` | ODB++ · Altium Designer | 16/16 | 0 | 0 |  |  |
| [ximtech/ai-meter](https://github.com/ximtech/ai-meter/tree/48e7643586860c21925f2264b75cabbd86e43fe0) `odb-ai-meter` | ODB++ · Altium Designer | 10/10 | 0 | 3 | 1 nets open |  |
| [ximtech/salt-energy](https://github.com/ximtech/salt-energy/tree/b640b63eb0197ce18c09caea390915c5d27084f0) `odb-salt-energy` | ODB++ · Altium Designer | 10/10 | 0 | 4 | 1 nets open |  |
| [yassinmtibaa/ISS396-Junior-Project](https://github.com/yassinmtibaa/ISS396-Junior-Project/tree/164853ef6509e3cc390f51194ab3fe9d853d6974) `odb-iss396-junior-project` | ODB++ · Altium Designer | 10/10 | 0 | 2 | 1 nets open |  |
| [DuPPadotnet/RGB_LED_Ring](https://github.com/DuPPadotnet/RGB_LED_Ring/tree/381316723cfed7d371f493a967c8b25462ca0ed1) `odb-rgb_led_ring` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [KoshiroRobot/Robotic-Actuator-and-ESC](https://github.com/KoshiroRobot/Robotic-Actuator-and-ESC/tree/4cc69d9a992622199c38c88cecfca23b02c0710b) `odb-robotic-actuator-and-esc` | ODB++ · Autodesk Fusion Electronics | 14/14 | 0 | 2 | copper_edge_clearance 20, 1 nets open |  |
| [Lucid19/Logic_Buck_Converter](https://github.com/Lucid19/Logic_Buck_Converter/tree/738b35e55fbd8871e4014c18fc8c76c2ce04e191) `odb-logic_buck_converter` | ODB++ · Altium Designer | 12/12 | 0 | 6 | hole_clearance 8, 1 nets open |  |
| [Lucid19/Motor_Control_Board](https://github.com/Lucid19/Motor_Control_Board/tree/0f20383615acc1c57b6cca413eadbfe51e43f121) `odb-motor_control_board` | ODB++ · Altium Designer | ✗ Motor.tgz has no copper layers: whoever exported it left them out |  |  |  |  |
| [Raf79000/DEEP](https://github.com/Raf79000/DEEP/tree/50e41bb1d890d22863f4487fef7de60b9250c728) `odb-deep` | ODB++ · Altium Designer | 10/10 | 0 | 14 | copper_edge_clearance 2, 1 nets open |  |
| [ReclaimerLabs/USB-C-Explorer](https://github.com/ReclaimerLabs/USB-C-Explorer/tree/1e312f194c6b402f8bfcd729c8bc48df8440bd78) `odb-usb-c-explorer` | ODB++ · Altium Designer | 10/10 | 0 | 4 | 2 nets open |  |
| [atom-computing/lombardo-extender-board](https://github.com/atom-computing/lombardo-extender-board/tree/998f2284785e1facded33623f8f9cd6125dc0f99) `odb-lombardo-extender-board` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [auxren/UA726_Replacement](https://github.com/auxren/UA726_Replacement/tree/372e0f5fefd5b1bc627d518d62c088904e57646e) `odb-ua726_replacement` | ODB++ · Altium Designer | 10/10 | 0 | 0 |  |  |
| [bantybanty/ESP8266-Deskop_Power](https://github.com/bantybanty/ESP8266-Deskop_Power/tree/6d3569e5af998bba4438fe7e70c99850e9e06391) `odb-esp8266-deskop_power` | ODB++ · Altium Designer | 10/10 | 0 | 16 | copper_edge_clearance 6, 1 nets open |  |
| [bantybanty/USB-SMB-ISO-CP2112](https://github.com/bantybanty/USB-SMB-ISO-CP2112/tree/1857050e2392f8236405b8bb042369a5560edf32) `odb-usb-smb-iso-cp2112` | ODB++ · Altium Designer | 10/10 | 0 | 2 | copper_edge_clearance 15, 1 nets open |  |
| [jx2014/USB_Oscope_STM32_H7232ZG](https://github.com/jx2014/USB_Oscope_STM32_H7232ZG/tree/325b93459a370a919e7a926f8310d1d10644bc64) `odb-usb_oscope_stm32_h7232zg` | ODB++ · Altium Designer | ✗ USB_Oscilloscope.tgz has no copper layers: whoever exported it left them out |  |  |  |  |
| [kelu124/lm3478](https://github.com/kelu124/lm3478/tree/9df61246af4ede3fb6f19e96a1d4bc55c76be29f) `odb-lm3478` | ODB++ · Altium Designer | 10/10 | 0 | 1 | copper_edge_clearance 1 |  |
| [micuco/Proiect_TSC](https://github.com/micuco/Proiect_TSC/tree/4b7a8efe9ebdb673754834c45139d5e7c164f03b) `odb-proiect_tsc` | ODB++ · Autodesk Fusion Electronics | 10/10 | 0 | 17 | copper_edge_clearance 39, shorting_items 6, 8 nets open |  |
| [mikeryan/SlideQuacker](https://github.com/mikeryan/SlideQuacker/tree/9d39f28750ad7d4d4f3639017a212948a01f338b) `odb-slidequacker` | ODB++ · Altium Designer | 10/10 | 0 | 27 | copper_edge_clearance 4, 1 nets open |  |
| [nivuciis/MacroPlay-HW](https://github.com/nivuciis/MacroPlay-HW/tree/daa2a85b4bc2f0b28d70acc36ef09ed69edbd67c) `odb-macroplay-hw` | ODB++ · Altium Designer | 10/10 | 0 | 0 |  |  |
| [phyx-be/TESS](https://github.com/phyx-be/TESS/tree/beba66c807a8facdf00fdbea026fdf54323a80ad) `odb-tess` | ODB++ · Altium Designer | 12/12 | 0 | 85 | copper_edge_clearance 34, hole_clearance 10, 1 nets open |  |
| [raphaelchang/infinity-hardware](https://github.com/raphaelchang/infinity-hardware/tree/2fde236207781acdfcb818a552eedbf06d97a6c2) `odb-infinity-hardware` | ODB++ · Altium Designer | 12/12 | 0 | 0 |  |  |
| [smartgrids-aau/Mechalino_Arena](https://github.com/smartgrids-aau/Mechalino_Arena/tree/c3a5273b03e7e33b3eaac7e9d5e9fa0ec81fee42) `odb-mechalino_arena` | ODB++ · Altium Designer | 10/10 | 0 | 8 | copper_edge_clearance 2, 1 nets open |  |
| [vksesham/nRF54L15_miniDevKit_Altium_PCB](https://github.com/vksesham/nRF54L15_miniDevKit_Altium_PCB/tree/8170836071ea7439bcd8e950b4f3c24266c8c735) `odb-nrf54l15_minidevkit_altium_pcb` | ODB++ · Altium Designer | 12/12 | 0 | 120 | copper_edge_clearance 80, shorting_items 41 |  |
| [weihaohuang131/ese516_team](https://github.com/weihaohuang131/ese516_team/tree/cfc6a87adeca077f8a58f527c35f2a91c9456cd1) `odb-ese516_team` | ODB++ · Altium Designer | 12/12 | 0 | 4 | 1 nets open |  |

