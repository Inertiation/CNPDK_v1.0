# CNPDK AI 自动化工具说明 / AI Automation Guide

## 1. 流程定位

本版本包含两个相互独立、顺序衔接的工具：

```text
netlist + TOP_reference.cir
        ↓
AI Layout v0.5.5
        ↓  LVS PASS，允许残留可修复走线DRC
AI DRC Repair v0.9.2
        ↓
独立KLayout DRC/LVS复核
```

AI Layout 中的模型只规划 Floorplan 参数；GDS、PCell、Via 阵列、路由和验证由确定性本地程序完成。AI DRC 中的模型只在已经生成并完成 DRC 的有限候选之间提供选择建议；候选仍须通过固定对象、连通性和 LVS 门禁。

## 2. 可移植路径策略

两个工具位于 `automation/`，内部 PDK 资源全部相对定位到`../../KLayout/tech/CNPDK/`。不要把工具目录单独移出仓库；如果确需独立部署，必须同步修改 `config.json` 中的相对路径。

KLayout 的可执行文件是外部依赖，默认配置为 `auto`。发现顺序为：

1. 环境变量 `KLAYOUT_EXE`；
2. 系统 `PATH` 中的 `klayout_app.exe`、`klayout.exe` 或 `klayout`；
3. 常见 Windows 安装目录。

Python 启动脚本优先使用 `py -3`，否则使用 `python`；DRC 控制器使用当前解释器。

## 3. AI Layout v0.5.5

输入工程目录必须包含 `netlist` 与 `TOP_reference.cir`，无需输入 GDS。程序生成五个本地候选和五个对应的 AI 变体，执行 PCell 放置、MOS 端口金属/Via 接入、M2 横向与M3 纵向布线、DRC/LVS 验证和候选排序。

LVS、器件放置 DRC、关键 Via/Contact/包围规则属于硬门禁，不计入软分。通过门禁后采用 100 分制比较面积利用率、线长、绕行、拥塞/间距裕量、Via 数量与版图扰动，最终分数保留四位小数。详细定义见
`automation/CNPDK_AI_LAYOUT/docs/02_门禁与评分制度.md`。

## 4. AI DRC Repair v0.9.2

输入工程目录至少包含一份主 GDS 与 `TOP_reference.cir`。输入 GDS 必须先确认 LVS PASS。程序只编辑 TOP cell 的 M1、Via1、M2、Via2、M3 及相关金属标签；MOS、PMOS、电阻、电容、GuardRing、Contact 阵列和器件子单元均为固定对象。

每个事务生成有限候选并重新执行 DRC；只有错误改善且 LVS 继续 PASS 的候选才可成为下一轮基线。最终只有 DRC=0、LVS=PASS 且几何质量门通过时才输出正式 repaired GDS。详细见 `automation/CNPDK_AI_DRC/docs/02_门禁与评分制度.md`。

## 5. API与数据安全

API Key 只能保存在环境变量 `DEEPSEEK_API_KEY` 中。模型不会直接接收或返回 GDS 二进制；程序传递的是结构化的网表摘要、规则/候选指标与受约束规划数据。

## 6. 验收原则

- 自动化结果必须在独立 KLayout 会话中重新运行仓库内的 DRC/LVS deck。
- LVS FAIL 不能通过容差、评分或 AI 判断放行。
- `PASS_TO_DRC_REPAIR` 表示可进入下游修复，不表示最终 DRC=0。
- `best_effort` 只用于诊断，不得称为完成版。
- 报告、Token 与 AI 调用记录用于审计，不替代物理验证数据库。

## English Summary

The repository contains two staged applications: AI Layout v0.5.5 generates
and verifies constrained layout candidates from a flat netlist; AI DRC Repair
v0.9.2 applies limited top-level interconnect edits to an LVS-clean baseline.
AI never replaces the deterministic geometry engine or the packaged DRC/LVS
decks. Repository resources use relative paths, while KLayout is discovered
through `KLAYOUT_EXE`, `PATH`, or common Windows locations.
