# 软件设计说明

> CNPDK v0.2 集成说明：本模块仍采用 v0.9.2 的修复事务和验证门禁，
> 仅将外部工具改为自动发现、将 PDK 资源改为相对仓库路径。

## v0.7.1 Via范围锚定修正

共同landing Region只用于判定可容纳范围和隔离网络，不再用于决定阵列位置。
求解器先用marker选择seed Via，再选择同时覆盖seed的M1/M2或M2/M3共同
landing连通分量；只有与seed距离相邻且接触同一分量的Via才进入同一簇。
阵列中心采用原簇包围盒中心。这样长距离重叠走线不会把阵列中心拉离原连接
位置，也不会把相邻网络的Via错误合并。

## v0.7.0 既有landing约束的Via阵列

Via簇事务读取M1/M2或M2/M3的层次化Region并求交集，选择与原Via簇接触的
共同landing连接区域。求解器以原Via数量为上限，从多到少枚举行列组合，
将阵列中心放在该区域包围盒中心，并检查“阵列外框+0.06um enclosure”是否
完全包含于真实Region，而不是只检查包围盒。选择数量最大、行列最接近、
面积最小的解。电源网不允许数量下降；无一颗合法cut可放置时停止。

器件内部金属通过层次结构参与DRC，但不进入可编辑Shape搜索。金属与器件
间距错误的两个方向候选中，器件侧会因找不到可移动TOP Path被拒绝，走线
侧只有在端点连接可证明、固定对象签名不变、DRC下降且LVS PASS时才接受。

## v0.6.0 复合错误调度

控制器不再按marker组大小直接选择任务，而是先按规则依赖排序：Via尺寸、
金属宽度、Via包围、Via间距、金属间距。相邻Via通过小于最小间距的递归
邻接关系构成局部簇。执行器尝试两种保留数量网格方向；如果局部簇没有
电源标签，可尝试保留至少一个Via的降冗余候选。所有候选同步补上下层
landing，随后完整DRC用于发现空间不足，完整LVS用于拦截意外短路。

固定对象硬门对所有非Via实例以及NWell、Active、Poly、N+/P+、Contact、
Cap Mark等禁止层建立事务前后签名。MOS、PMOS、Guardring、电阻、电容和
Contact阵列的位置或几何一旦变化，Worker在写出候选前立即报错。

## v0.5.1 完整移动/加宽事务

移动和加宽不再是单一 Path 属性修改。执行器先记录直接连接端点相对目标
中心线的锚点偏移，再完成目标修改并重建唯一正交端点：中心锚点保持为零，
正/负边界锚点映射到新的半线宽，合法的内部偏移保持不变。随后候选仍需
依次通过局部执行、完整 DRC 和完整 LVS。一个端点出现多个同层候选时按
T/十字节点处理，当前版本拒绝该候选，不猜测需要移动的分支。

## v0.5.0 几何质量阶段

迭代执行器仍以可编辑 Path 为单位完成移动、拉伸、加宽和 Via 修复。
只有迭代结果已经达到 DRC=0、LVS PASS，控制器才进入最终几何阶段：

1. `RoutingGraph` 描述事务直接影响的局部节点；
2. `JunctionClassifier` 区分直线、L 型、T 型、十字、Via 和歧义节点；
3. `JunctionRebuilder` 第一阶段只允许直线、唯一 L 型和 Via；
4. `finalize_geometry.py` 对 TOP cell 的 M1/M2/M3 drawing 做 Region 归并；
5. `GeometryQualityGate` 检查归并报告；
6. 对归并后的 GDS 重新运行完整 DRC 和 LVS。

最终 DRC 或 LVS 任一失败，状态变为
`STOPPED_GEOMETRY_QUALITY_GATE`，输出只能进入 `best_effort`，不能命名为
`repaired.gds`。Contact、Via、Label、实例、PCell 和子单元不参加归并。

## 需求

输入为电气正确的版图与参考网表，目标是在不改变器件、端口和拓扑的条件下消除受支持的顶层互连DRC。规则文件是不可变验证基准；AI在一个精确策略中参与有限候选选择，确定性程序负责几何执行和验证。

## 核心接口

```python
parse_lyrdb(path) -> list[DRCMarker]
group_markers(markers, margin) -> list[MarkerGroup]
proposals_for_group(group, limit) -> list[RepairProposal]
apply_proposal(...) -> (repair_metadata, ProcessResult)
run_drc(...) -> (marker_count, report_path, ProcessResult)
DeepSeekPolicy.choose(candidates, strategy) -> (candidate_id, reason)
run_lvs(...) -> (PASS_or_FAIL, report_path, ProcessResult)
RepairController.run() -> run_directory
RepairController.run() -> run_directory
score_plan(...) -> PlanScore
```

## 安全不变量

1. 原始GDS、参考网表和Rule Deck只读。
2. Worker只修改Top Cell指定金属Path、顶层普通Via、直接连接的Via实例位置、
   必要的相邻层Path连接端、局部金属包围补片和附着Label；不进入任何子单元内部。
3. 单段Path平移前后点数必须相同，禁止生成补偿短枝。
4. 候选必须减少DRC才有资格运行LVS。
5. 候选必须LVS PASS才允许成为下一轮输入。
6. 任何无法证明安全的情况均停止或回滚。
7. 单Plan每次只能从最近一个DRC改善且LVS PASS的状态继续。
8. 固定对象契约、拓扑保持和LVS PASS为淘汰条件，不进入加权评分。
9. 单Plan最多50个事务。
10. VDD/VSS禁止减宽和减少Via；相关执行器尚未开放时配置仍保持锁定。
11. Via必须作为M1/Via1/M2或M2/Via2/M3完整实例移动，不能只移动cut。
12. Via位于相邻层金属唯一端点时，该端点必须同步移动，即使旧金属仍可覆盖；
    Via位于Path中段时，继续覆盖新Via即可保持原Path。
13. 相邻金属的远端、多分支节点和原GDS既有分支不得被整理或删除。
14. 同层拐角只允许移动唯一Path端点；目标段和连接段必须落在同一junction，
    两条Path点数均保持不变，不生成补偿毛刺或额外分支。

## 多Plan评分顺序

1. 固定对象执行契约；
2. 网络拓扑与LVS；
3. DRC是否为0；
4. 新增DRC类别；
5. 剩余DRC数量；
6. 修改Shape数量；
7. 累计位移。

排序采用字典序，不允许LVS失败通过其他分数补偿。

## 扩展方法

新增规则需要三个部分：

1. 在 `SUPPORTED_RULES` 登记规则元数据；
2. 在KLayout Worker中增加独立动作处理器；
3. 增加一份包含GDS、reference、lyrdb、lvsdb的Golden Case及单元/集成测试。

不要在通用Worker中加入“删除Marker附近图形”等不可审计操作。
