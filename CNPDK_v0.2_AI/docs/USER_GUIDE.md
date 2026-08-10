# CNPDK User Guide / CNPDK 使用手册

### 1. 手册说明

本手册介绍如何使用CNPDK完成以下工作：

- 新建CNPDK版图；
- 放置和修改PCell；
- 使用Via、Contact和金属层连接器件；
- 添加LVS能够识别的网络标签；
- 运行DRC和LVS；
- 使用参数扫描、环境检查和回归测试工具；
- 查看器件参数和项目验证结果。

如果CNPDK还没有安装，请先阅读`INSTALLATION.md`。

---

### 2. 快速开始

#### 2.1 新建Layout

1. 启动KLayout。
2. 新建一个Layout。
3. 将Technology设置为`CNPDK`。
4. 建议将数据库单位DBU设置为：

   ```text
   0.001 µm
   ```

5. 创建一个顶层Cell，例如：

   ```text
   TOP
   ```

6. 尽早保存版图，建议使用GDS格式。

LVS规则需要知道当前GDS的保存目录，因此不要一直使用未保存的临时Layout。

#### 2.2 打开CNPDK Library

在Libraries面板中选择：

```text
CNPDK
```

正常情况下可以看到：

- NMOS
- PMOS
- 电阻P_PO_SAB
- 电容MIM
- 金属通孔
- 接触孔
- GuardRing

如果没有看到Library，请先运行`pymacros/library.py`，然后重新检查。

---

### 3. 放置和修改PCell

#### 3.1 放置器件

1. 在Libraries面板中选择器件。
2. 将器件放入当前顶层Cell。
3. 选中器件实例。
4. 打开实例属性窗口。
5. 修改参数并确认。

PCell会根据参数重新生成几何图形。一般不需要进入PCell内部手动画图。

#### 3.2 不要随意Flatten

在普通版图编辑中，可以保留PCell实例结构。这样便于以后修改W、L、NF等参数。

以下情况才考虑Flatten：

- 导出给不支持PCell的工具；
- 制作最终静态GDS副本；
- 调试某个几何问题。

Flatten之后，器件会变成普通图形，不能再通过PCell参数窗口修改。

---

### 4. MOS器件的基本使用

#### 4.1 NMOS

NMOS主要由以下图层组成：

- Active：有源区；
- Poly：栅极；
- N+ Implant：形成N型源漏区；
- Contact：连接源漏扩散区；
- M1：源漏金属引出。

NMOS本体位于P型衬底中。CNPDK第一版不在NMOS PCell内部生成body tap，建议在器件外放置P+ GuardRing，并通过M1把GuardRing连接到VSS。

#### 4.2 PMOS

PMOS结构与NMOS相似，但它位于N-Well中，并使用P+ Implant形成源漏区。

CNPDK第一版不在PMOS PCell内部生成N-Well tap，建议在PMOS外放置N+ N-Well GuardRing，并通过M1连接到VDD。

#### 4.3 Fingers的含义

`NF`表示沟道数量。

例如：

```text
W = 4 µm
NF = 4
```

表示总宽度为4 µm，由4个并排沟道组成。CNPDK中的`W`是总宽度，不是每根Finger的宽度。

当Gate Contact Position选择`None`时，各根栅极不会自动连在一起，使用者可以按电路需要自行布线。

当选择`Top`或`Bottom`时，PCell会在上方或下方生成Poly Bus、Contact阵列和M1栅极引出。

---

### 5. GuardRing的使用

GuardRing有两种类型：

| 类型 | 主要用途 | 常见连接 |
|---|---|---|
| N+ N-Well | 为PMOS的N-Well提供阱接触 | VDD |
| P+ P-Substrate | 为NMOS周围的P型衬底提供接触 | VSS |

使用步骤：

1. 放置GuardRing。
2. 选择类型。
3. 设置内部宽度和内部高度。
4. 调整位置，使需要保护的器件位于环内。
5. 使用M1将环上的接触金属连接到目标电位。

GuardRing的内部尺寸是中间空白区域的尺寸，不是整个环的外部尺寸。

---

### 6. 电阻与电容

#### 6.1 P+ Poly SAB电阻

CNPDK提供一个简单的P+ Poly SAB电阻。

它使用多晶硅作为电阻主体，SAB层阻止电阻区域形成低阻硅化物，两端通过Contact和M1引出。

估算公式：

```text
R = Rsheet × L / W
```

其中：

- `Rsheet`：方块电阻；
- `L`：电阻长度；
- `W`：电阻宽度。

默认方块电阻为：

```text
311 Ω/□
```

该数值用于项目计算和流程验证，不代表晶圆厂保证的实测值。

#### 6.2 MIM电容

CNPDK的MIM电容使用：

- M2作为下极板；
- FuseTop作为上极板；
- Via2把上极板连接到M3；
- Capacitor Mark用于器件识别。

估算公式：

```text
C = ca × L × W
```

默认单位面积电容：

```text
ca = 0.002 pF/µm²
```

下极板可以直接从M2引出。上极板通过Via2连接到M3。

---

### 7. Contact、Via

#### 7.1 Contact

CNPDK提供：

- Active–M1 Contact；
- Poly–M1 Contact。

Contact只连接指定的底层和M1。它不会因为几何上经过其他图层，就自动把所有图层连接在一起。

#### 7.2 Via

CNPDK提供：

- M1–M2 Via；
- M2–M3 Via。

Via必须同时与正确的上下金属层重叠，才能形成电连接。

---

### 8. 添加网络标签

LVS通过标签名称识别顶层端口和网络。

常用标签层：

| 金属 | 标签层 |
|---|---:|
| M1 | 34/10 |
| M2 | 36/10 |
| M3 | 42/10 |

添加标签时要注意：

1. 标签必须使用对应金属的Label层；
2. 标签放置点必须落在对应金属内部；
3. 同一网络的名称必须完全一致；
4. 注意大小写，例如`VDD`和`vdd`可能被当成不同名称；
5. 标签显示尺寸通常不影响LVS，真正重要的是图层、名称和放置位置。

---

### 9. 运行DRC

DRC用于检查几何图形是否满足设计规则，例如：

- 最小宽度；
- 最小间距；
- Contact或Via尺寸；
- 金属包围；
- Implant包围；
- MIM和电阻识别层关系。

基本步骤：

1. 保存当前GDS。
2. 打开CNPDK整合DRC规则。
3. 确认当前顶层Cell正确。
4. 运行规则。
5. 在Marker Database Browser中查看错误。
6. 双击错误，定位到对应版图位置。
7. 修改后重新运行，直到错误数量为0。

DRC报告为0只表示几何规则通过，不代表电路连接一定正确。连接关系需要使用LVS检查。

具体规则与错误编号请阅读`DRC_REFERENCE.md`。

---

### 10. 运行LVS

LVS用于比较：

```text
版图提取电路  vs.  原理图参考网表
```

基本步骤：

1. 在Virtuoso中完成原理图。
2. 通过auCdl导出CDL网表。
3. 将网表放到GDS所在目录。
4. 运行`v_netlist_k_cir.py`转换宏。
5. 确认生成：

   ```text
   <名称>_reference.cir
   ```

6. 在KLayout中打开并保存需要验证的GDS。
7. 确认当前Cell是顶层Cell。
8. 运行CNPDK整合LVS规则。
9. 在Netlist Database Browser中查看结果。

验证通过时，应同时确认：

- 顶层电路匹配；
- Pins匹配；
- Nets匹配；
- Devices匹配；
- W、L、R、C等参数匹配。

不能只因为脚本没有弹出报错，就认为LVS已经通过。

具体器件识别和网络提取逻辑请阅读`LVS_REFERENCE.md`。

---

### 11. 自动化工具

#### 11.1 环境检查

```powershell
python tools\CNPDK_install_check.py --check
```

用于检查文件结构、Python语法、图层和绝对路径残留。

#### 11.2 PCell参数扫描

在KLayout中新建一个空Layout，确认CNPDK Library已经加载，然后运行：

```text
tools/CNPDK_PCell_Parameter_Sweep.py
```

脚本会生成`CNPDK_PCELL_SWEEP`测试Cell，批量放置不同参数的器件。

说明文字使用`200/0`测试层。该层不是制造层，正式导出版图时应删除或排除。

#### 11.3 自动化回归

```powershell
python tools\CNPDK_regression.py
```

该脚本会检查安装包、重新加载Library、生成固定PCell矩阵、运行DRC，并在存在Golden测试数据时运行LVS。

结果保存在：

```text
tests/regression_output/
```

#### 11.4 AI自动布局布线与DRC修复

- `automation/CNPDK_AI_LAYOUT`：从 `netlist` 与 `TOP_reference.cir` 生成十个
  受约束候选，执行DRC/LVS门禁并按100分制排序。
- `automation/CNPDK_AI_DRC`：从LVS PASS的GDS出发，仅修改允许的顶层互连，
  逐事务重新运行DRC/LVS。

两者均提供Windows UI和系统调试。它们是面向小型模拟版图的工程原型，不能替代
工业APR、人工模拟匹配/可靠性优化或最终sign-off。

---

### 12. PCell参数参考

#### 12.1 NMOS和PMOS

| 参数 | 含义 | 说明 |
|---|---|---|
| Length / L | 沟道长度 | 影响沟道几何长度 |
| Total Width / W | 总沟道宽度 | 多指结构中所有Finger的总宽度 |
| Fingers / NF | 沟道数量 | 将总宽度分成多个并排沟道 |
| Gate Contact Position | 栅极引出位置 | None、Top或Bottom |
| Add Labels | 添加器件内部标签 | 主要用于观察和调试 |

#### 12.2 P+ Poly SAB电阻

| 参数 | 含义 |
|---|---|
| Length | 电阻主体长度 |
| Width | 电阻主体宽度 |
| Sheet Resistance | 方块电阻，默认311 Ω/□ |
| Estimated Resistance | 按Rsheet×L/W得到的估算值 |

#### 12.3 MIM电容

| 参数 | 含义 |
|---|---|
| Length | 极板长度 |
| Width | 极板宽度 |
| Capacitance Density / ca | 单位面积电容，默认0.002 pF/µm² |
| Estimated Capacitance | 按ca×L×W得到的估算值 |

#### 12.4 Via和Contact

| 参数 | 含义 |
|---|---|
| Type | 选择连接层 |
| Rows | 阵列行数 |
| Columns | 阵列列数 |
| Cut | 孔尺寸 |
| Spacing | 孔间距 |
| Enclosure | 上下材料对孔的包围 |

#### 12.5 GuardRing

| 参数 | 含义 |
|---|---|
| Ring Type | N+ N-Well或P+ P-Substrate |
| Inner Width | 环内部空白区域宽度 |
| Inner Height | 环内部空白区域高度 |
