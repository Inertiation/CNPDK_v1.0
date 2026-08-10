# CNPDK v0.2 — 180 nm Mini-PDK 与 AI 辅助版图自动化平台

> 基于 **KLayout、Python 与 Cadence Virtuoso** 构建的中英双语个人
> Mini-PDK 工程原型，覆盖 Technology、PCell、DRC、LVS、原理图支持、
> 自动布局布线与互连 DRC 修复。

<p align="center">
  <img src="CNPDK_v0.2_AI/docs/images/ai-layout/generated-layout-complex.png" width="96%" alt="CNPDK AI-generated complex analog layout">
</p>

本项目面向 PDK/CAD/EDA 工程流程研究，将传统 Mini-PDK 与两个封版自动化应用整合为一条可复现链路：

```text
Technology / PCell / DRC / LVS
               ↓
netlist + TOP_reference.cir
               ↓
AI Layout v0.5.5：Floorplan规划、PCell放置、曼哈顿布线、候选评分
               ↓
LVS PASS + 可修复互连DRC
               ↓
AI DRC Repair v0.9.2：有限候选修复、固定对象保护、逐轮DRC/LVS
               ↓
独立KLayout DRC=0 / LVS PASS复核
```

| 模块 | 已实现能力 | 封版/验证状态 |
|---|---|---|
| Technology | 180 nm风格图层、显示属性、dbu、Library绑定 | 已完成 |
| PCell | Via、Contact、NMOS、PMOS、GuardRing、Poly电阻、MIM电容 | 参数化生成并纳入DRC/LVS流程 |
| DRC | 按图层分类和编号的简化设计规则 | 支持独立错误与复合错误用例 |
| LVS | MOS、电阻、电容提取、端口/网络/器件比较 | 代表性组合电路已MATCH |
| Virtuoso | Symbol、Base CDF、auCdl参考网表输出 | 已接入LVS流程 |
| AI Layout | 5种本地策略 + 5种AI变体、整版LVS修复、100分制评分 | v0.5.5封版 |
| AI DRC Repair | M1/M2/M3/Via/Label受控修改、固定器件保护、人工交接 | v0.9.2封版 |

代表性回归案例结果：

| 案例 | 输入/处理 | 结果 |
|---|---|---|
| AI Layout复杂电路 | 10种初始策略与整版LVS修复候选 | 胜出候选81.2792/100、放置DRC=0、LVS PASS、最终互连DRC=17 |
| AI DRC综合修复 | 初始44个DRC marker | 22轮后DRC=0、LVS继续PASS |
| 保守人工交接 | 输入包含不支持的层次化/复杂拓扑错误 | 保留最后LVS PASS版本并输出23项人工处理清单 |

## 1. CNPDK核心：PCell、DRC与LVS

### 参数化器件

NMOS/PMOS 支持 `W`、`L`、`NF`、栅极引出方向和端口标签；Via、Contact与GuardRing支持阵列及几何参数；电阻与MIM电容包含器件识别层和参数估算。

<p align="center">
  <img src="CNPDK_v0.2_AI/docs/images/pdk/nmos-pcell-parameters.png" width="92%" alt="Bilingual NMOS PCell parameters in KLayout">
</p>

*KLayout中的双语NMOS PCell参数界面与生成版图。*

### DRC与LVS证据

| 综合DRC无marker | LVS Cross Reference匹配 |
|---|---|
| ![DRC zero markers](CNPDK_v0.2_AI/docs/images/pdk/drc-zero-markers.png) | ![LVS pass](CNPDK_v0.2_AI/docs/images/pdk/lvs-cross-reference-pass.png) |

- DRC deck覆盖N-Well、Active、Poly、注入层、Contact、M1/M2/M3、Via及器件专用规则；
- LVS支持NMOS、PMOS、P+ Poly SAB电阻与MIM电容；
- M1/M2/M3 Label统一使用datatype 10；
- 电阻/电容只采用deck中明确配置的数值容差，短路、断路和端口错误不允许容差放行。

## 2. AI辅助自动布局布线 v0.5.5

AI不直接生成GDS。五次独立模型调用只返回受约束的Floorplan参数；PCell实例化、端口Via阵列、M2横向/M3纵向布线、DRC/LVS与评分全部由本地确定性程序执行。

| 桌面控制台 | 十种候选评分与交接报告 |
|---|---|
| ![AI Layout UI](CNPDK_v0.2_AI/docs/images/ai-layout/control-console.png) | ![Candidate score report](CNPDK_v0.2_AI/docs/images/ai-layout/candidate-score-report.png) |

候选执行“先硬门禁、后软评分”：器件放置DRC、关键Via/Contact规则与LVS属于硬门禁；通过门禁后按100分制比较面积利用率、线长、绕行、拥塞裕量和Via数量，最终得分保留四位小数。

| 复杂网表生成版图 | 实际CNPDK LVS验证 |
|---|---|
| ![Generated complex layout](CNPDK_v0.2_AI/docs/images/ai-layout/generated-layout-complex.png) | ![Generated layout LVS pass](CNPDK_v0.2_AI/docs/images/ai-layout/generated-layout-lvs-pass.png) |

图示复杂案例的胜出候选为LVS PASS，但仍有17个普通互连DRC，因此状态是`PASS_TO_DRC_REPAIR`，而不是最终sign-off。该设计明确区分“自动布局交付”和“最终DRC闭合”。

## 3. AI辅助DRC修复 v0.9.2

修复器从一份已经LVS PASS的GDS出发，只允许修改TOP cell中的M1、Via1、M2、Via2、M3及相关金属标签。MOS、PMOS、电阻、电容、GuardRing、Contact阵列和器件子单元均为硬锚点。

### 修复前

| 原始版图 | 初始DRC：44个marker |
|---|---|
| ![Layout before repair](CNPDK_v0.2_AI/docs/images/ai-drc/layout-before-repair.png) | ![DRC before repair](CNPDK_v0.2_AI/docs/images/ai-drc/drc-before-44-markers.png) |

### 修复后

| 修复后版图 | DRC：0个marker |
|---|---|
| ![Layout after repair](CNPDK_v0.2_AI/docs/images/ai-drc/layout-after-repair.png) | ![DRC after repair](CNPDK_v0.2_AI/docs/images/ai-drc/drc-after-zero-markers.png) |

<p align="center">
  <img src="CNPDK_v0.2_AI/docs/images/ai-drc/lvs-after-repair-pass.png" width="86%" alt="LVS remains matched after AI-assisted DRC repair">
</p>


*同一修复结果重新运行LVS，端口、网络和器件保持匹配。*

每个事务都重新运行DRC；候选只有在错误改善且LVS继续PASS时才能成为下一轮基线。程序还会检查固定对象签名、网络拓扑、允许图层、几何质量和电源Via/线宽保护。

### 无法安全修复时保守停止

<p align="center">
  <img src="CNPDK_v0.2_AI/docs/images/ai-drc/manual-handoff-report.png" width="82%" alt="Unsupported DRC manual handoff report">
</p>


对于层次化PCell内部金属、固定Via阵列、复杂分支或无法唯一判断的拓扑，程序不会强行修改，而是保留最后一个LVS PASS版本并报告规则、数量、拒绝原因和人工建议。这是安全门禁的一部分，不将 `best_effort` 结果描述成已修复版。

## 4. 软件架构

```text
UI / CLI
  ├─ 配置与环境检查
  ├─ DeepSeek受约束规划/候选选择
  ├─ 本地候选生成与评分
  ├─ KLayout批处理几何Worker
  ├─ Immutable DRC Wrapper
  ├─ Immutable LVS Wrapper
  ├─ 固定对象与拓扑硬门禁
  └─ JSON审计报告、Token统计与人工交接
```

外部Python负责流程、状态机、评分和报告；KLayout内置Python/pya负责PCell与GDS几何操作。模型不会直接读写GDS，也不能修改rule deck或绕过LVS。

## 5. 目录结构

```text
CNPDK_v0.2_AI/
├─ KLayout/tech/CNPDK/
│  ├─ CNPDK.lyt
│  ├─ CNPDK.lyp
│  ├─ pymacros/
│  ├─ drc/
│  ├─ lvs/
│  └─ tools/
├─ automation/
│  ├─ CNPDK_AI_LAYOUT/   # v0.5.5
│  └─ CNPDK_AI_DRC/      # v0.9.2
├─ docs/
│  └─ images/            # README精选验证截图
├─ examples/
└─ virtuoso/
```

两个自动化工具通过相对路径访问仓库内的Technology、PCell、DRC和LVS，不包含开发者用户名或固定盘符。KLayout优先读取 `KLAYOUT_EXE`，其次从系统PATH和常见Windows安装目录发现；API Key只从 `DEEPSEEK_API_KEY` 环境变量读取。

## 6. 快速开始

### 环境

- Windows 11
- KLayout 0.30.9
- Python 3.12.x
- DeepSeek兼容Chat Completions API（可选；无Key时使用确定性后备策略）

如果KLayout没有加入PATH：

```bat
setx KLAYOUT_EXE "<KLayout安装目录>\klayout_app.exe"
```

如需AI策略：

```bat
setx DEEPSEEK_API_KEY "你的API Key"
```

### 启动工具

```text
automation/CNPDK_AI_LAYOUT/00_start_ui.bat
automation/CNPDK_AI_DRC/00_start_ui.bat
```

首次运行应先点击“系统调试”，确认KLayout、PCell、DRC、LVS和工程输入全部通过。

## 7. 测试与可复现性

- AI DRC单元测试：38项；
- AI Layout单元测试：18项；
- 发布包已执行相对路径解析、敏感路径扫描和ZIP完整性检查；
- 最终版图仍需在目标Windows/KLayout环境中独立运行真实DRC/LVS。

单元测试：

```bat
cd automation\CNPDK_AI_DRC
py -3 -m unittest discover -s tests\unit -v

cd ..\CNPDK_AI_LAYOUT
py -3 -m unittest discover -s tests\unit -v
```

## 8. 文档

- [安装说明](CNPDK_v0.2_AI/docs/INSTALLATION.md)
- [使用手册](CNPDK_v0.2_AI/docs/USER_GUIDE.md)
- [DRC规则参考](CNPDK_v0.2_AI/docs/DRC_REFERENCE.md)
- [LVS流程与提取逻辑](CNPDK_v0.2_AI/docs/LVS_REFERENCE.md)
- [AI自动化工具说明](CNPDK_v0.2_AI/docs/AI_AUTOMATION.md)
- AI Layout与AI DRC目录内分别包含设计、评分制度、边界与验收文档

## 9. 当前限制

- 规则参考公开资料并经过简化，不对应任何晶圆厂官方工艺包；
- 当前自动布局器主要支持平坦、小规模模拟网表和CNPDK已登记器件；
- DRC修复器只处理许可的顶层互连，不修改器件内部几何；
- 不包含生产SPICE模型、PEX、density、antenna、ESD、latch-up、EM/IR或可靠性sign-off；
- 自动结果仍需要版图工程师审核和独立Golden DRC/LVS复核。

---

## English Summary

CNPDK v0.2 is a bilingual 180 nm CMOS Mini-PDK and AI-assisted layout
automation prototype built with KLayout, Python, and Cadence Virtuoso. It
integrates Technology definitions, parameterized devices, DRC/LVS decks,
schematic/netlist support, a frozen AI Layout v0.5.5 candidate generator, and a
frozen AI DRC Repair v0.9.2 interconnect repair application.

AI is restricted to floorplan planning or selection among locally generated and
verified candidates. Deterministic KLayout workers create and modify geometry;
the packaged DRC and LVS decks remain the verification authority. The showcased
regression reduced 44 DRC markers to zero while preserving LVS, while unsupported
topologies are conservatively handed off to an engineer.

This repository is a portfolio and workflow-research project, not a
foundry-qualified PDK. It has not been fabricated and does not include
production models, PEX, reliability sign-off, or silicon correlation.
