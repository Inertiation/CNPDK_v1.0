# CNPDK Installation Guide / CNPDK 安装说明

### 1. 文档目的

本文说明如何在新电脑上安装和检查 CNPDK。

CNPDK 的版图、PCell、DRC 和 LVS 主要运行在 **KLayout** 中；原理图 Symbol、CDF 和 CDL 网表功能运行在 **Cadence Virtuoso** 中。只使用版图功能时，可以只安装 KLayout 部分。

---

### 2. 建议软件环境

| 软件 | 建议环境 | 主要用途 |
|---|---|---|
| KLayout | 0.28或更高版本，项目开发时使用0.30.9 | PCell、版图、DRC、LVS |
| Python | 3.8或更高版本 | 安装检查和自动化脚本 |
| Cadence Virtuoso | 可选，Linux环境 | Symbol、CDF、原理图和CDL网表 |

KLayout内部已经带有可供宏使用的Python环境，因此运行PCell不需要另外安装`pya`。

---

### 3. 安装包结构

安装前请确认发布包至少包含：

```text
CNPDK_v0.2_AI/
├─ KLayout/tech/CNPDK/   # Technology、PCell、DRC、LVS与基础工具
├─ automation/
│  ├─ CNPDK_AI_LAYOUT/
│  └─ CNPDK_AI_DRC/
├─ docs/
├─ examples/
└─ virtuoso/
```

请保持发布包相对结构不变。安装KLayout Technology时复制完整的`KLayout/tech/CNPDK`；运行两个AI工具时保留整个发布包，不要只复制单独脚本。

---

### 4. Windows下安装KLayout部分

#### 4.1 复制Technology目录

关闭KLayout，然后把完整的`CNPDK`文件夹复制到用户Technology目录：

```text
%USERPROFILE%\KLayout\tech\CNPDK
```

安装完成后的示例：

```text
%USERPROFILE%\KLayout\tech\CNPDK\CNPDK.lyt
%USERPROFILE%\KLayout\tech\CNPDK\CNPDK.lyp
%USERPROFILE%\KLayout\tech\CNPDK\pymacros\library.py
```

如果你的KLayout用户目录位于其他位置，也可以安装到对应的`tech`目录。用户名和盘符只属于本机安装路径，不应写死在CNPDK内部脚本中。

#### 4.2 启动并选择Technology

1. 启动KLayout。
2. 新建或打开一个Layout。
3. 在Technology选择位置选择`CNPDK`。
4. 打开Libraries面板，确认可以看到`CNPDK` Library。
5. 展开Library，确认NMOS、PMOS、电阻、MIM、Via、Contact和GuardRing均可见。

#### 4.3 Library没有自动加载时

如果Technology已经出现，但Libraries面板没有`CNPDK`：

1. 打开`Macros > Macro Development`。
2. 找到或导入：

   ```text
   CNPDK\pymacros\library.py
   ```

3. 确认解释器为Python。
4. 勾选`Run on start-up`，或确保文件顶部保留：

   ```python
   # $autorun
   ```

5. 按`Shift+F5`运行一次。
6. 重新查看Libraries面板；必要时重启KLayout。

不要分别重复运行多个会注册同名`CNPDK` Library的入口脚本。正式安装应以`library.py`作为统一注册入口。

---

### 5. 环境检查

打开Windows PowerShell或命令提示符，进入CNPDK根目录，然后运行：

```powershell
python tools\CNPDK_install_check.py --check
```

环境检查主要确认：

- `CNPDK.lyt`和`CNPDK.lyp`是否存在；
- `pymacros`、`drc`、`lvs`和`tools`目录是否完整；
- PCell Python文件能否通过语法检查；
- Layer Properties是否包含预期图层；
- 文件中是否残留旧电脑的绝对路径；
- 当前系统是否能找到KLayout。

如果命令行找不到KLayout，可以在运行回归测试时指定程序路径：

```powershell
python tools\CNPDK_regression.py --klayout "%KLAYOUT_EXE%"
```

也可以设置环境变量：

```powershell
set KLAYOUT_EXE=<KLayout安装目录>\klayout_app.exe
```

---

### 6. 安装后的快速检查

建议按以下顺序确认安装有效：

1. 新建一个Layout并选择CNPDK Technology。
2. 从CNPDK Library放置一个NMOS。
3. 修改W、L、NF和Gate Contact Position。
4. 确认版图会随参数更新。
5. 再分别放置Via、Contact、电阻和MIM电容。
6. 保存测试GDS。
7. 运行整合DRC，确认规则可以打开并生成报告。

如果需要完整检查，可运行：

```powershell
python tools\CNPDK_regression.py
```

回归报告默认保存在：

```text
CNPDK\tests\regression_output\
```

首次安装时，如果尚未放入LVS Golden测试版图，LVS项目显示`SKIP`是正常现象；这不等于LVS规则失败。

---

### 7. Virtuoso部分安装

只有需要使用CNPDK原理图Symbol、CDF和CDL网表功能时，才需要安装这一部分。

#### 7.1 准备Virtuoso Library

假设CNPDK原理图库位于：

```text
<CNPDK_ROOT>/virtuoso/CN_PDK
```

该目录应包含Virtuoso Library所需的cell、symbol、CDF或相关数据库文件。

#### 7.2 修改cds.lib

在Virtuoso启动目录的`cds.lib`中增加：

```text
DEFINE CN_PDK /实际安装路径/CNPDK/virtuoso/CN_PDK
```

例如：

```text
DEFINE CN_PDK /home/user/PDK/CNPDK/virtuoso/CN_PDK
```

这里的路径需要根据Linux电脑上的实际位置填写。这个设置属于本机Virtuoso环境，不应该写入可移植的KLayout脚本。

#### 7.3 启动检查

1. 从包含正确`cds.lib`的目录启动Virtuoso。
2. 在Library Manager中确认`CN_PDK`可见。
3. 打开NMOS、PMOS、电阻和MIM的symbol。
4. 新建测试schematic并放置器件。
5. 按端口连线，检查Symbol连接点是否正常。
6. 生成auCdl/CDL网表，确认器件模型名和W、L等参数能够输出。

KLayout Library名称使用`CNPDK`，Virtuoso原理图库历史名称使用`CN_PDK`。两者名称不同不会影响LVS，只要参考网表中的器件模型名与LVS规则一致。

---

### 8. 常见安装问题

#### 找不到CNPDK Technology

- 确认`CNPDK.lyt`位于`KLayout\tech\CNPDK`中；
- 确认没有多套嵌套目录，例如`CNPDK\CNPDK\CNPDK.lyt`；
- 重启KLayout。

#### Technology存在，但没有PCell Library

- 运行`pymacros/library.py`；
- 确认解释器是Python；
- 确认脚本设置为启动时运行；
- 查看Console中是否有`ModuleNotFoundError`。

#### 出现`ModuleNotFoundError`

- 确认`library.py`与其他PCell文件都在同一个`pymacros`目录；
- 不要只复制`library.py`；
- 保留文件名，例如`nmos.py`、`pmos.py`，不要随意加括号或版本后缀。

#### 图层颜色或名称不正确

- 确认`CNPDK.lyp`与`CNPDK.lyt`处于同一根目录；
- 检查`CNPDK.lyt`是否使用相对路径引用`CNPDK.lyp`；
- 重新选择CNPDK Technology并加载Layer Properties。

#### DRC或LVS无法运行

- 确认版图已经保存；
- 确认规则文件位于`drc`或`lvs`目录；
- LVS时确认GDS目录中存在对应的`*_reference.cir`；
- 检查当前打开的Cell是否为需要验证的顶层Cell。
