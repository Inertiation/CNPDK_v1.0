# CNPDK AI DRC Repair FINAL v0.9.2

> 最终稳定交付版。核心代码保持已测试的v0.9.2，不包含已撤销的Via阵列重建实验。
> 本目录现作为 CNPDK v0.2 的集成组件发布；PDK内部资源均通过相对路径访问。
> 建议先阅读 `docs/01_软件使用说明.md`、`docs/02_门禁与评分制度.md` 和
> `docs/03_版本边界与验收.md`。

当前实现版本：`0.9.2`。系统从一份LVS PASS基线运行一个精确修复计划，
并提供面向版图工程师的Windows桌面控制台。

## 图形界面

双击 `00_start_ui.bat` 启动。UI提供六个运行控制按钮，以及帮助和可选提示词入口：

1. 文件输入：选择同时包含一个主GDS和 `TOP_reference.cir` 的工程文件夹；`netlist`可选。
2. 系统调试：检查KLayout、Python、PDK规则文件、API和工程输入。
3. 程序运行：后台启动修复，界面保持响应。
4. 暂停/继续：只在两次事务之间安全暂停，不冻结正在写文件的KLayout进程。
5. 终止运行：在安全检查点停止，保留最后一个LVS PASS版本。
6. Reset重置：清空输入、日志、状态、进度和本次Token显示，不删除历史运行结果。

运行状态采用彩色标识，区分暂未运行、调试、运行、等待暂停、已暂停、
安全终止、自动完成、人工接管及异常结束。所有按钮操作都写入带时间戳日志。

DeepSeek成功响应中的prompt/completion/reasoning/cache/total token会逐次累计；
确定性选择不会虚报为AI调用，失败且未返回usage的请求只计失败次数。

“帮助”按钮在程序内部显示功能、工程目录、标准操作流程和硬约束。
“提示词（可选）”允许版图工程师输入候选选择偏好；提示词只作为AI规划
建议，不能直接编辑GDS或绕过LVS、固定器件、连接保持和允许层门禁。

运行进度包含轮次、DRC数量、当前规则和LVS状态。正常完成、人工接管或
用户终止后都会生成 `repair_report.json`、
`remaining_DRC.lyrdb` 和最后验证版图。复杂分支不会被强制修改，而会在
报告中列出DRC类别、数量、原因、marker坐标和人工处理建议。

运行结束后不再调用浏览器或生成HTML报告。程序直接打开内部报告窗口，
通过“自动修复”“需要人工处理”“AI与Token”三个页签展示结果。

v0.8.0 删除实验性的Via阵列重建，恢复单个Via尺寸、间距及上下层
包围金属修复。新增受控规则转换：线宽修复即使暂时产生有限的间距
错误，只要原错误类别减少且LVS仍PASS即可进入下一轮。随后通过整条
Manhattan走线及其直接连接端点的同步移动，将并行走线逐级向外部空白
区域展开。MOS、PMOS、电阻、电容、GuardRing和Contact阵列仍为硬锚点。

v0.7.1 修复v0.7.0的Via范围锚定错误。阵列中心恢复为原局部Via簇中心，
不再使用可能很长的共同金属连通区域中心；Via聚类同时受上下层共同landing
连通分量约束，距离接近但属于其他landing/网络的Via不会被合并。由于本版
禁止外扩landing，调度改为Metal Width → Via Enclosure → Via Size → Via
Space → Metal Space。确定性Via候选从同一状态失败后不再重复运行。

v0.7.0 内置用户补齐金属Label后的复合测试GDS。Via尺寸和间距使用一个
确定性阵列重建事务：删除局部违规Via簇，计算上下层既有金属的真实层次化
交集，在该交集的连接区域中心生成满足cut、space和双层enclosure的最大
合法阵列。新阵列和所需包围矩形必须完全位于原有共同landing内，本事务
不新增或外扩金属；电源标签附近无法保留原Via数量时直接拒绝。

金属与器件发生间距错误时，器件实例及其内部金属仍为固定障碍物。程序只
匹配TOP cell可移动Path；指向器件边缘的候选会被拒绝，指向顶层走线的候选
才有资格移动，并继续接受固定对象签名、DRC和LVS三重验证。迭代上限提高
到100。

v0.6.0 是复合错误验收版。默认输入切换到 `AIDRC_003_COMPOSITE`，包含
125 个 marker。相邻 Via 尺寸/间距错误不再逐个处理，而是形成 Via 簇，
分别尝试保留数量的横/纵网格重排，以及仅限非电源网的降冗余候选。每次
Via 簇修复同步生成上下层 landing 金属，并由完整 DRC/LVS 拒绝空间不足、
包围不足或意外短路的候选。

调度顺序改为 Via Size → Metal Width → Via Enclosure → Via Space → Metal
Space。MOS、PMOS、Guardring、电阻、电容、Contact 阵列和禁止工艺层均由
事务前后签名硬门保护；任何变化都会直接拒绝候选。

v0.5.1 将连接重建并入每一次移动和加宽事务。移动同层连接时不再
强制中心线对齐，而是保留原来的中心/边界/内部偏移锚点；Path 加宽时，
边界锚定的正交连接端点会同步移动到新的金属边界。无法唯一识别的
T 型、十字节点拒绝执行并回滚候选。

v0.5.0 新增最终几何质量门。所有修复事务结束后，程序只对 TOP cell
中的 M1/M2/M3 drawing 图形进行同层 Region 归并，消除独立 Path 重叠时
显示的内部边界；Label、Via、Contact、实例和所有子单元均不修改。归并后
必须重新获得 DRC=0 与 LVS PASS，否则不会输出为 repaired.gds。

局部连接策略分为 RoutingGraph、JunctionClassifier、JunctionRebuilder 和
GeometryQualityGate。第一阶段允许直线、唯一 L 型端点和 Via 节点；T 型、
十字和歧义节点继续保守拒绝，防止为了美观误删合法分支。
每轮只让AI在已经完成DRC验证的有限候选中选择，排序目标为：DRC数量最少、
修改对象更少、充分且最小的位移。固定对象执行契约和LVS仍是硬门禁。

单Plan最多执行50个事务。VDD/VSS默认禁止减宽和减少Via。v0.4新增横向
Manhattan走线、金属增宽、普通Via尺寸/间距和金属包围Via候选执行器。所有新动作
仍须在用户的Windows/KLayout 0.30.9环境通过综合回归，不能仅凭候选生成视为修复成功。

面向 CNPDK 的约束驱动、AI 辅助 DRC 自动修复工程原型。

系统输入一份已经通过 LVS、但存在少量顶层互连 DRC 的 GDS。程序保持 DRC/LVS Rule Deck、参考网表和器件子单元不变，对顶层允许图层生成有限候选，执行 DRC 验证，再由 DeepSeek V4 Pro 或确定性后备策略选择候选，最后以 LVS 作为硬门槛。

## 1. 本版本的实际能力

已经完成并带真实回归数据验证的核心闭环：

- 读取 KLayout `.lyrdb`；
- 合并同一对边产生的多个共线 Marker；
- 识别顶层 M1/M2/M3 曼哈顿 Path 的竖直间距错误；
- 移动Path的局部竖直段，同时保持同一路径既有相邻段的连续性；
- 单段Path整体平移，不再为保留旧端点生成H形补偿短枝；
- 识别端点直接连接的层次化Via1/Via2实例并同步移动；
- Via原本位于另一侧金属唯一端点时，该端点无条件同步移动；
- Via原本位于另一侧金属中段时，只要仍覆盖新Via就保持不动；
- 不清理、不美化原GDS已经存在的分支；
- 每轮最多生成三个候选；
- 每个候选运行固定 CNPDK DRC；
- DeepSeek 只选择已经完成 DRC 的候选；
- API 失败时采用确定性后备策略；
- 候选只有 LVS PASS 才能成为下一轮基线；
- 保存每轮 GDS、DRC/LVS 数据库、日志、哈希和决策记录。

v0.4新增、等待综合用例实机验证的执行器：

- 水平M1/M2/M3 Path沿Y方向移动及直接连接邻域联动；
- M1/M2/M3 Path只增宽、不减宽；
- 顶层普通Via1/Via2尺寸扩展；
- 顶层普通Via1/Via2间距移动候选；
- M1/M2对Via1、M2/M3对普通Via2的局部包围补片；
- 同一状态下某个问题组无合法候选时，转试其他问题组，避免反复空跑。

规则表现在完整登记综合用例中的14类规则。v0.3.2的竖直间距变换已有实机回归；v0.4新增动作属于受DRC/LVS硬门禁保护的实验执行器。任何候选只要不降低DRC、产生LVS错误或无法定位顶层可编辑图形，都会被拒绝并回滚。

## 2. 软件架构

```text
run.py / Windows BAT
        |
        v
Environment Check
        |
        v
RepairController (single precision plan)
        |-- Marker Parser (.lyrdb)
        |-- Candidate Generator
        |-- KLayout Repair Worker (pya)
        |-- Immutable DRC Wrapper
        |-- DeepSeek Policy / Deterministic Fallback
        |-- Immutable LVS Wrapper
        `-- Audit Log / Checkpoint / Final Output
```

外部 Python 3.12 控制流程和文件管理；KLayout 内置 Python/pya 只负责 GDS 几何修改。这样不需要在系统 Python 中安装 `pya`。

## 3. 第一次运行

### 3.1 解压

在整包中的固定位置为：

```text
CNPDK_v0.2_AI\automation\CNPDK_AI_DRC
```

请保持 `automation` 与 `KLayout` 的相对目录关系。工具不会覆盖 PDK 源码。

### 3.2 确认 LVS 标签层

打开整包中的：

```text
..\..\KLayout\tech\CNPDK\lvs\CNIC_PDK_LVS.lylvs
```

确认存在：

```ruby
metal3_label = labels(42, 10)
```

### 3.3 设置 DeepSeek API Key

不要把 Key 写进任何 `.py`、`.json` 或 `.bat`。在 CMD 中执行一次：

```bat
setx DEEPSEEK_API_KEY "你自己的API Key"
```

关闭 CMD，再打开新 CMD，环境变量才会生效。不要把含有真实 Key 的命令截图或提交 GitHub。

没有 Key 时程序仍可运行，但决策日志会标记为 `AI_FALLBACK`。

### 3.4 环境检查

双击：

```text
01_check_environment.bat
```

所有阻塞项应显示 `PASS`。API Key 未设置只显示 `WARN`。

### 3.5 运行修复

双击：

```text
02_run_ai_drc.bat
```

程序默认运行自带的 `AIDRC_002_ALL_RULES` 综合用例。基线报告包含14类规则、
44个KLayout Marker并已人工确认LVS匹配。程序只执行一个精确Plan，不再重复
运行最小扰动、拥塞疏散和大裕量三个相似分支。
完成后查看：

```text
runs\日期_时间\summary.txt
runs\日期_时间\repair_history.json
runs\日期_时间\final\repaired.gds
runs\日期_时间\final\TOP_reference.cir
```

只有 `summary.txt` 中 `Pass gate: PASS`，并且至少一个Plan达到 DRC=0、
LVS=PASS并通过固定对象执行契约时，结果才算完成。最终采用的版图是
`final/repaired.gds`，完整事务记录位于 `repair_history.json`。

当程序移动 M1/M2/M3 走线时，位于被移动线段内部、且处在对应Label datatype
10上的端口标签会同步移动；标签名称不会修改。端点直接连接的Via实例跟随目标
金属移动，Via内部上下层金属补片和cut保持为同一个层次化单元。相邻层顶层Path
的唯一连接端同步跟随Via，防止留下伸出段；远端和既有分支保持不变。Via如果
原本位于Path中段，则在继续覆盖新Via时不修改该Path。

如果没有修复成功，程序只会创建：

```text
best_effort/last_verified.gds
best_effort/remaining_DRC.lyrdb
```

其中存在的GDS只是各分支最后一个仍保持LVS正确的诊断版本，不能称为修复结果。

## 4. 具体运行逻辑

1. 检查KLayout、Python、Technology、Layer、DRC/LVS和输入文件。
2. 建立一个 `PRECISION_MIN_DRC_THEN_MIN_CHANGE` 精确Plan。
3. 使用0.02 um默认工艺裕量，避免依靠过度放大的偶然修复。
4. 将输入GDS和参考网表复制到事务目录。
5. 运行基准DRC和LVS；基准LVS失败立即停止。
6. 解析 `.lyrdb` 中的规则、Cell和Edge Pair坐标。
7. 按规则、方向和局部坐标把重复Marker合并为问题组。
8. 按各Plan的 `规则最小值 + 规划裕量` 计算目标尺寸、间距或包围。
9. 为对应规则生成最多三个有限几何候选。
10. KLayout修改TOP Cell中的目标Path和直接Via实例位置，不进入Via子单元内部，
    也不进入MOS、电阻、电容和Guard Ring子单元。
11. 对每个候选执行DRC；错误不减少的候选不参与选择。
12. DeepSeek按当前Plan策略选择；API异常时执行相同目标的确定性后备策略。
13. 对准备接受的候选执行LVS，并包含顶层端口检查。
14. LVS失败则尝试下一个候选；全部失败则回滚。
15. DRC=0且LVS=PASS时结束；否则进入下一事务，单Plan最多50个事务。
16. 输出唯一的 `repaired.gds`；失败时只输出诊断用 `last_verified.gds`。
17. 最终目录附带可手动复验的 `TOP_reference.cir`。

## 5. 更换输入版图

编辑 `config.json`：

```json
"input_gds": "你的版图.gds",
"reference_netlist": "你的版图_reference.cir"
```

建议GDS和参考网表使用完全相同的文件名前缀。输入版图必须先人工确认LVS PASS。

## 6. 主要模块

| 模块 | 职责 |
|---|---|
| `config.py` | 配置和路径类型化 |
| `environment.py` | 环境和M3 Label一致性检查 |
| `marker_parser.py` | 解析 `.lyrdb` Marker |
| `candidate_generator.py` | Marker分组和有限候选生成 |
| `repair_runner.py` | 调用KLayout几何修复Worker |
| `deck_runner.py` | 包装固定DRC/LVS，注入I/O路径 |
| `deepseek_client.py` | DeepSeek决策和确定性后备 |
| `controller.py` | 迭代、回滚、硬门控和审计 |
| `multi_plan.py` | 保留的可选多Plan编排模块，默认不调用 |
| `plan_scoring.py` | 硬门禁与字典序评分 |
| `apply_repair.py` | KLayout/pya曼哈顿Path变换 |

## 7. 异常处理

- 找不到工具或规则文件：运行前停止；
- M3 Label不是42/10：运行前停止；
- 基准LVS失败：禁止修改；
- Marker不受支持：输出未支持状态；
- 找不到Marker对应Path：候选执行失败，不修改输入；
- DRC没有减少：拒绝候选；
- LVS失败：拒绝并回滚；
- API超时、401、网络失败：确定性后备；
- 当前问题组无改善：记录为受阻并尝试同一状态的其他问题组；
- 出现重复GDS哈希：停止；
- 达到50轮：输出未完成结果，不宣称PASS。

## 8. 测试

双击：

```text
03_run_unit_tests.bat
```

单元测试同时验证旧Golden Case和新综合报告的14类规则、44个Marker、候选动作覆盖、规则包装、AI策略、LVS硬淘汰、单Plan配置和KLayout 0.30.9 Label接口。完整KLayout几何、DRC和LVS集成测试必须在用户的Windows/KLayout 0.30.9环境运行。

## 9. 工程边界

本项目是工程原型，不是Foundry签核工具。它不会修改DRC/LVS规则，不进行PEX性能优化，也不保证处理没有Golden Case覆盖的任意几何。扩展到宽度、Via包围和Via间距时，应沿用“一类错误一个可复现用例、DRC=0、LVS PASS、不可修改层哈希不变”的发布标准。

v0.3已建立长距离一维规划所需的Plan、事务和评分框架，但当前执行器尚未开放
任意远距离移动。必须先从更复杂测试版图构建障碍物、器件保护区和合法移动区间，
才能安全生成长距离落点；在此之前不会把未经证明的AI坐标写入GDS。
