# AIDRC_003_COMPOSITE

最终复合回归夹具，基线包含 125 个 DRC marker，并已经由用户确认 LVS
通过。主要压力来自拥挤的 Via1/Via2 尺寸与间距，同时包含 M1/M2/M3
宽度、间距和 Via enclosure。默认 `config.json` 已指向此夹具。

验收时必须同时确认：固定器件和 Contact 阵列未移动、Via 簇完成原子重排、
上下层 landing 金属存在、最终 DRC=0、LVS PASS、几何质量门 PASS。
