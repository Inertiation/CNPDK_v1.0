# CNPDK DRC Rule Reference / CNPDK DRC规则说明

### 1. DRC

DRC是Design Rule Check的缩写，用于检查版图几何图形是否满足设定的制造规则。

DRC只检查版图几何关系。DRC为0不代表电路连接一定正确，网络和器件一致性需要通过LVS检查。

---

### 2. 规则文件与运行方法

整合DRC文件位于：

```text
CNPDK/drc/
```

运行步骤：

1. 在KLayout中打开并保存需要检查的GDS。
2. 确认当前顶层Cell正确。
3. 打开整合DRC规则。
4. 按`Shift+F5`运行。
5. 在Marker Database Browser中查看错误。
6. 双击错误，定位到对应几何位置。
7. 修改版图并重新运行。

---

### 3. 错误编号方法

错误名称采用：

```text
组号.序号_LAYER.RULE_NAME
```

例如：

```text
7.2_M1.MIN_SPACE
```

表示：

- `7`：Metal1规则组；
- `2`：该组中的第2条规则；
- `M1.MIN_SPACE`：Metal1最小间距。

同一图层的错误会集中排列，便于定位和维护。

SAB和FuseTop目前没有独立的全局规则，因此编号中保留了相应分组位置，但具体器件规则归入`RES_MK`和`CAP_MK`。

---

### 4. 输入图层

| 名称 | GDS Layer/Datatype | 用途 |
|---|---:|---|
| N-Well | 21/0 | PMOS阱区 |
| Active | 22/0 | 有源区 |
| Poly | 30/0 | MOS栅极和Poly电阻 |
| P+ Implant | 31/0 | P型注入 |
| N+ Implant | 32/0 | N型注入 |
| Contact | 33/0 | Active/Poly到M1 |
| Metal1 | 34/0 | 第一层金属 |
| Via1 | 35/0 | M1到M2 |
| Metal2 | 36/0 | 第二层金属 |
| Via2 | 38/0 | M2到M3或MIM上极板到M3 |
| Metal3 | 42/0 | 第三层金属 |
| SAB | 49/0 | 硅化物阻挡 |
| FuseTop | 75/0 | MIM上极板 |
| Resistor Mark | 110/5 | 电阻识别 |
| Capacitor Mark | 117/5 | MIM电容识别 |

Label层用于LVS网络命名，不参与当前几何DRC。

---

### 5. 派生区域的含义

规则内部会根据绘制图层计算一些“逻辑区域”。它们不是额外的GDS图层。

| 派生区域 | 通俗解释 |
|---|---|
| MOS Gate | Poly与Active交叠的区域 |
| NMOS Gate | 位于N+ Active、N-Well外部的MOS Gate |
| PMOS Gate | 位于P+ Active、N-Well内部的MOS Gate |
| Active Contact | 位于Active上的Contact |
| Poly Contact | 位于Poly上的Contact |
| Resistor Poly | Poly与Resistor Mark交叠的区域 |
| MIM Top | FuseTop与Capacitor Mark交叠的区域 |
| MIM Bottom | 与MIM Top对应的M2下极板 |
| Normal Via2 | 不属于MIM上极板连接的普通Via2 |

---

### 6. 完整规则列表

#### 6.1 N-Well规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 1.1 | N-Well最小宽度 | 0.86 µm |
| 1.2 | N-Well最小间距 | 0.60 µm |
| 1.3 | N-Well对PMOS P+ Active的包围 | 0.43 µm |
| 1.4 | N-Well对N+ Well Tap的包围 | 0.12 µm |

#### 6.2 Active规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 2.1 | Active最小宽度 | 0.22 µm |
| 2.2 | Active最小间距 | 0.28 µm |
| 2.3 | Active必须被N+或P+ Implant完整覆盖 | 必须覆盖 |

`2.3`用于避免出现没有器件类型定义的Active。

#### 6.3 Poly和Gate规则

| 编号 | 检查内容 | 最小值或要求 |
|---|---|---:|
| 3.1 | Poly最小宽度 | 0.18 µm |
| 3.2 | Poly最小间距 | 0.24 µm |
| 3.3 | NMOS栅长 | 0.28 µm |
| 3.4 | PMOS栅长 | 0.28 µm |
| 3.5 | Active Contact到MOS Gate间距 | 0.15 µm |
| 3.6 | Poly Contact到Active间距 | 0.17 µm |
| 3.7 | Contact不得位于有效MOS Gate上 | 禁止 |

MOS器件身份由LVS负责识别，因此总DRC中不使用`MOS.GATE.UNDEFINED`规则。

#### 6.4 N+ Implant规则

| 编号 | 检查内容 | 最小值或要求 |
|---|---|---:|
| 4.1 | N+最小宽度 | 0.40 µm |
| 4.2 | N+最小间距 | 0.40 µm |
| 4.3 | N+对NMOS Active的包围 | 0.16 µm |
| 4.4 | N+对N-Well Tap Active的包围 | 0.16 µm |
| 4.5 | N+对NMOS Gate的包围 | 0.23 µm |
| 4.6 | N+与P+不得重叠 | 禁止重叠 |

#### 6.5 P+ Implant规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 5.1 | P+最小宽度 | 0.40 µm |
| 5.2 | P+最小间距 | 0.40 µm |
| 5.3 | P+对PMOS Active的包围 | 0.16 µm |
| 5.4 | P+对P-Substrate Tap Active的包围 | 0.16 µm |
| 5.5 | P+对PMOS Gate的包围 | 0.23 µm |

#### 6.6 Contact规则

| 编号 | 检查内容 | 最小值或要求 |
|---|---|---:|
| 6.1 | Contact尺寸 | 0.22 µm |
| 6.2 | Contact间距 | 0.25 µm |
| 6.3 | Contact下方必须存在Active或Poly | 必须存在 |
| 6.4 | 一个Contact不得同时连接Active和Poly | 禁止 |
| 6.5 | Active对Contact的包围 | 0.07 µm |
| 6.6 | Poly对Contact的包围 | 0.07 µm |

#### 6.7 Metal1规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 7.1 | M1宽度 | 0.23 µm |
| 7.2 | M1间距 | 0.23 µm |
| 7.3 | M1对Contact的包围 | 0.06 µm |
| 7.4 | M1对Via1的包围 | 0.06 µm |

#### 6.8 Via1规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 8.1 | Via1尺寸 | 0.26 µm |
| 8.2 | Via1间距 | 0.26 µm |

#### 6.9 Metal2规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 9.1 | M2宽度 | 0.28 µm |
| 9.2 | M2间距 | 0.28 µm |
| 9.3 | M2对Via1的包围 | 0.06 µm |
| 9.4 | M2对普通Via2的包围 | 0.06 µm |

#### 6.10 Via2规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 10.1 | Via2尺寸 | 0.26 µm |
| 10.2 | Via2间距 | 0.26 µm |

总DRC没有规定所有Via2都必须位于FuseTop内部，也没有规定所有Via2上方必须存在M3。普通M2–M3连接和MIM连接会根据几何位置分别处理。

#### 6.11 Metal3规则

| 编号 | 检查内容 | 最小值 |
|---|---|---:|
| 11.1 | M3宽度 | 0.28 µm |
| 11.2 | M3间距 | 0.28 µm |
| 11.3 | M3对普通Via2的包围 | 0.06 µm |

#### 6.12 SAB说明

SAB可能用于不同类型的非硅化结构，因此没有规定“所有SAB都必须属于电阻”。

电阻相关的SAB关系由Resistor Mark触发，并归入13.x规则组。

#### 6.13 Resistor Mark电阻规则

| 编号 | 检查内容 | 最小值或要求 |
|---|---|---:|
| 13.1 | RES_MK定义的Poly电阻宽度 | 0.80 µm |
| 13.2 | RES_MK定义的Poly电阻间距 | 0.40 µm |
| 13.3 | 电阻区域到Active间距 | 0.60 µm |
| 13.4 | 电阻区域到无关Poly间距 | 0.60 µm |
| 13.5 | P+对电阻区域的包围 | 0.30 µm |
| 13.6 | RES_MK必须被Poly覆盖 | 必须覆盖 |
| 13.7 | RES_MK必须位于SAB内部 | 必须位于内部 |
| 13.8 | 电阻SAB到端头Contact间距 | 0.22 µm |

规则以Resistor Mark为触发条件，因此普通Poly不会被误判为电阻Poly。

#### 6.14 Capacitor Mark电容规则

| 编号 | 检查内容 | 最小值或要求 |
|---|---|---:|
| 15.1 | CAP_MK必须与FuseTop完全重合 | 必须重合 |
| 15.2 | FuseTop最小尺寸 | 5.00 µm × 5.00 µm |
| 15.3 | FuseTop间距 | 0.60 µm |
| 15.4 | M2对MIM上极板的包围 | 0.60 µm |
| 15.5 | MIM下极板到无关M2间距 | 1.20 µm |
| 15.6 | MIM上极板Via2间距 | 0.50 µm |
| 15.7 | FuseTop对MIM Via2的包围 | 0.40 µm |
| 15.8 | M3对MIM Via2的包围 | 0.12 µm |
