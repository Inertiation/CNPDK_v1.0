# -*- coding: utf-8 -*-
"""
CNPDK Netlist-Driven AutoLayout Generator v0.5.5
================================================

用途
----
在KLayout当前已经保存的空白Layout/Cell中，读取同目录下由
v_netlist_k_cir.py生成的“*_reference.cir”，调用CNPDK PCell完成
基础器件放置，并使用M2横向、M3纵向的曼哈顿方式完成网络连接。
v0.5.5保持每个MOS独立Guardring与v0.4.4稳定路由骨架，
仅对Source/Drain恢复全长M2-Via2-M3阵列；Gate仍停留在M2。

第一版支持
----------
* CNPDK_NMOS
* CNPDK_PMOS
* CNPDK_RPPOLY
* CNPDK_MIMCAP
* 单个平坦.SUBCKT
* 每个MOS独立Guardring
* VDD左侧M3、VSS右侧M3、IN上侧M3、OUT下侧M3
* 电阻自动选择0/90度方向，电阻/电容紧凑放在MOS右下侧
* MOS/Guardring、电阻、MIM硬Keep-Out
* MIM PLUS/MINUS局部专用逃逸，不再建立远端双M3主干

重要限制
--------
* 本程序是第一版启发式布局器，不是通用模拟版图综合工具。
* Worker本身只负责几何生成；外层Controller负责自动运行DRC/LVS。
* 它使用与当前CNPDK DRC一致的合法基础尺寸，但复杂或拥塞电路
  仍必须以实际CNPDK DRC/LVS结果为准。
* 不支持层次化子电路实例、未知器件模型和受控源。
* 为防止破坏已有工作，当前Cell非空时程序会停止。

安装
----
建议通过KLayout的Macro Development把本文件导入为Python
“General Layout macro (*.lym)”，设置“Show in menu”，不要设置
“Run on start-up”。
"""

import math
import os
import re
import json
import sys
from collections import defaultdict

import pya


# ======================================================================
# 1. CNPDK接口与规则数据库（单位均为um，图形坐标运行时转换为DBU）
# ======================================================================

LIBRARY_NAME = "CNPDK"

PCELL_NMOS = "NMOS"
PCELL_PMOS = "PMOS"
PCELL_RESISTOR = "电阻P_PO_SAB"
PCELL_MIM = "电容MIM"
PCELL_GUARDRING = "GuardRing"

MODEL_NMOS = "CNPDK_NMOS"
MODEL_PMOS = "CNPDK_PMOS"
MODEL_RESISTOR = "CNPDK_RPPOLY"
MODEL_MIM = "CNPDK_MIMCAP"

SUPPORTED_MODELS = {
    MODEL_NMOS,
    MODEL_PMOS,
    MODEL_RESISTOR,
    MODEL_MIM,
}

# GDS Layer/Datatype
L_POLY_LABEL = pya.LayerInfo(30, 10)
L_METAL1 = pya.LayerInfo(34, 0)
L_METAL1_LABEL = pya.LayerInfo(34, 10)
L_VIA1 = pya.LayerInfo(35, 0)
L_METAL2 = pya.LayerInfo(36, 0)
L_METAL2_LABEL = pya.LayerInfo(36, 10)
L_VIA2 = pya.LayerInfo(38, 0)
L_METAL3 = pya.LayerInfo(42, 0)
L_METAL3_LABEL = pya.LayerInfo(42, 10)

# 用户确认的布局约束
DEVICE_MIN_SPACE = 0.50
GUARDRING_CLEARANCE = 0.50
SIGNAL_WIDTH = 0.38
POWER_RAIL_WIDTH = 1.00
OUTER_MARGIN = 1.00

# 器件硬Keep-Out。除本器件自身端口逃逸外，其他网络不得进入。
MOS_KEEP_OUT = 0.50
RES_KEEP_OUT = 0.50
# DRC 15.5要求MIM底板边缘到无关M2边缘至少1.20um。
# 普通0.38um M2按中心线布线，因此取1.40um中心线Keep-Out。
MIM_KEEP_OUT = 1.40

# 当前整合DRC中的互连规则
M1_MIN_SPACE = 0.23
M2_MIN_SPACE = 0.28
M3_MIN_SPACE = 0.28
# Via1与Via2必须分别建模。旧版共用0.26um临界尺寸，Via2在
# 数据库取整、阵列邻接和后续布尔处理中缺少任何签核裕量。
VIA1_SIZE = 0.26
VIA1_SPACE = 0.26
VIA1_ENCLOSURE = 0.06

# Via2采用高于规则下限的生成尺寸/间距。DRC下限仍是0.26um，
# 这里的0.28/0.30um是生成裕量，不是修改PDK规则。
VIA2_SIZE = 0.28
VIA2_SPACE = 0.30
VIA2_ENCLOSURE = 0.07

# 1.0um电源轨与0.38um信号M3的中心距离至少为：
# 0.50 + 0.28 + 0.19 = 0.97um。
M3_POWER_SIGNAL_CENTER_SPACE = (
    0.5 * POWER_RAIL_WIDTH
    + M3_MIN_SPACE
    + 0.5 * SIGNAL_WIDTH
)

# 规则理论下限为0.66um；取0.80um避免数据库取整和局部落脚区
# 把平行金属重新推回临界间距。
ROUTING_PITCH = 0.80
ROUTING_CHANNEL_MARGIN = 0.80

# MOS区与无源器件区之间预留一条Keep-Out之外的布线走廊。
PASSIVE_REGION_GAP = 2.80
PASSIVE_SIDE = "RIGHT"
CHANNEL_SCALE = 1.0
PASSIVE_ORDER_POLICY = "RES_NEAR_CORE"
PASSIVE_ESCAPE_POLICY = "OUTWARD"
PASSIVE_TRACK_OFFSET = 0.0
REPAIR_AFFECTED_NETS = set()
REPAIR_ATTEMPT = 0
ADAPTIVE_PASSIVE_GAP = True
PASSIVE_PACK_MODE = "AUTO"
PASSIVE_PACK_MODE_USED = "UNSET"
EFFECTIVE_PASSIVE_GAP = PASSIVE_REGION_GAP

# 参考人工版图：源漏长条采用1xN阵列，栅极横条采用Nx1阵列。
# 窄边允许扩到Via1合法包围宽度；长边仅在能多容纳一颗Via时扩0.10um。
TERMINAL_STRAP_END_EXTENSION = 0.10

# 电阻、电容教学默认参数
DEFAULT_SHEET_RESISTANCE = 311.0
DEFAULT_CAP_DENSITY = 0.002  # pF/um^2
MIM_MIN_SIDE = 5.0
MIM_MAX_SIDE = 100.0


# ======================================================================
# 2. UI消息
# ======================================================================

def show_info(message):
    pya.MessageBox.info(
        "CNPDK自动布局 v0.5.5",
        message,
        pya.MessageBox.Ok
    )


def show_error(message):
    pya.MessageBox.critical(
        "CNPDK自动布局错误",
        message,
        pya.MessageBox.Ok
    )


def runtime_value(name, default=""):
    value = globals().get(name)
    return str(value) if value is not None and str(value).strip() else default


# ======================================================================
# 3. 通用数值、坐标和图形函数
# ======================================================================

def spice_value_to_float(value_text):
    """把SPICE数值转换为SI浮点数。"""
    text = value_text.strip().strip("{}")
    match = re.match(
        r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
        r"([A-Za-z]+)?$",
        text
    )
    if not match:
        raise ValueError("无法识别SPICE数值：{}".format(value_text))

    number = float(match.group(1))
    suffix = (match.group(2) or "").upper()
    multipliers = {
        "": 1.0,
        "T": 1e12,
        "G": 1e9,
        "MEG": 1e6,
        "K": 1e3,
        "M": 1e-3,
        "U": 1e-6,
        "N": 1e-9,
        "P": 1e-12,
        "F": 1e-15,
    }
    if suffix not in multipliers:
        raise ValueError("不支持的SPICE单位：{}".format(suffix))
    return number * multipliers[suffix]


def parameter_value(tokens, name, default=None):
    pattern = re.compile(
        r"^" + re.escape(name) + r"=(.+)$",
        re.IGNORECASE
    )
    for token in tokens:
        # Virtuoso auCdl可能把参数写成$W=、$L=。
        match = pattern.match(token.lstrip("$"))
        if match:
            return match.group(1)
    return default


def um_parameter(tokens, name, default_um):
    value = parameter_value(tokens, name)
    if value is None:
        return float(default_um)
    return spice_value_to_float(value) * 1.0e6


def snap_um(value_um):
    return round(float(value_um) / ROUTING_PITCH) * ROUTING_PITCH


class Geometry(object):
    """在当前Layout中创建符合基础互连规则的矩形与通孔。"""

    def __init__(self, layout, top_cell):
        self.layout = layout
        self.top_cell = top_cell
        self.dbu = layout.dbu

        self.m1 = layout.layer(L_METAL1)
        self.via1 = layout.layer(L_VIA1)
        self.m2 = layout.layer(L_METAL2)
        self.m2_label = layout.layer(L_METAL2_LABEL)
        self.via2 = layout.layer(L_VIA2)
        self.m3 = layout.layer(L_METAL3)
        self.m3_label = layout.layer(L_METAL3_LABEL)
        self._via1_array_keys = set()
        self.via1_cut_count = 0
        self.terminal_strap_count = 0
        self.source_drain_m3_stack_count = 0
        self.terminal_via2_cut_count = 0
        self.terminal_strap_area_dbu2 = 0
        self.degraded_single_via_terminals = 0
        self.active_net = None
        self.route_length_by_net = defaultdict(float)
        self.segment_count_by_net = defaultdict(int)
        self.via2_count = 0
        self._segment_keys = set()
        self.protected_regions = []
        self.allowed_protected_record_id = None
        self.passive_route_intrusion_count = 0

    def set_protected_regions(self, records):
        """将无源器件Keep-Out注册为顶层布线硬障碍。"""
        self.protected_regions = [
            (id(record), record["device"]["name"], record["keepout"])
            for record in records
            if record["device"]["kind"] in ("RES", "MIM")
            and record.get("keepout") is not None
        ]

    @staticmethod
    def _strict_overlap(first, second):
        return (
            first.left < second.right and first.right > second.left
            and first.bottom < second.top and first.top > second.bottom
        )

    def _assert_not_in_passive_keepout(self, layer_index, box):
        if layer_index not in (self.m1, self.m2, self.m3):
            return
        for record_id, device_name, keepout in self.protected_regions:
            if record_id == self.allowed_protected_record_id:
                continue
            if self._strict_overlap(box, keepout):
                self.passive_route_intrusion_count += 1
                raise RuntimeError(
                    "布线侵入无源器件硬Keep-Out：{} / net={}".format(
                        device_name, self.active_net or "UNKNOWN"
                    )
                )

    def u(self, value_um):
        return int(round(float(value_um) / self.dbu))

    def um(self, value_dbu):
        return float(value_dbu) * self.dbu

    def point(self, x_um, y_um):
        return pya.Point(self.u(x_um), self.u(y_um))

    def box(self, x1_um, y1_um, x2_um, y2_um):
        x1, x2 = sorted((self.u(x1_um), self.u(x2_um)))
        y1, y2 = sorted((self.u(y1_um), self.u(y2_um)))
        return pya.Box(x1, y1, x2, y2)

    def insert_box(self, layer_index, x1, y1, x2, y2):
        box = self.box(x1, y1, x2, y2)
        self._assert_not_in_passive_keepout(layer_index, box)
        self.top_cell.shapes(layer_index).insert(box)
        return box

    def pad(self, layer_index, x, y, size=SIGNAL_WIDTH):
        half = 0.5 * size
        return self.insert_box(
            layer_index,
            x - half, y - half,
            x + half, y + half
        )

    def horizontal(self, layer_index, y, x1, x2, width=SIGNAL_WIDTH):
        half = 0.5 * width
        if abs(x2 - x1) < 1.0e-12:
            return self.pad(layer_index, x1, y, width)
        key = (layer_index, "H", round(y, 9), round(min(x1, x2), 9),
               round(max(x1, x2), 9), round(width, 9))
        if key in self._segment_keys:
            return None
        self._segment_keys.add(key)
        if self.active_net is not None:
            self.route_length_by_net[self.active_net] += abs(x2 - x1)
            self.segment_count_by_net[self.active_net] += 1
        return self.insert_box(
            layer_index,
            min(x1, x2) - half, y - half,
            max(x1, x2) + half, y + half
        )

    def vertical(self, layer_index, x, y1, y2, width=SIGNAL_WIDTH):
        half = 0.5 * width
        if abs(y2 - y1) < 1.0e-12:
            return self.pad(layer_index, x, y1, width)
        key = (layer_index, "V", round(x, 9), round(min(y1, y2), 9),
               round(max(y1, y2), 9), round(width, 9))
        if key in self._segment_keys:
            return None
        self._segment_keys.add(key)
        if self.active_net is not None:
            self.route_length_by_net[self.active_net] += abs(y2 - y1)
            self.segment_count_by_net[self.active_net] += 1
        return self.insert_box(
            layer_index,
            x - half, min(y1, y2) - half,
            x + half, max(y1, y2) + half
        )

    def add_via1(self, x, y):
        """M1-Via1-M2，0.26um cut和0.06um包围。"""
        landing = VIA1_SIZE + 2.0 * VIA1_ENCLOSURE
        self.pad(self.m1, x, y, landing)
        self.pad(self.via1, x, y, VIA1_SIZE)
        self.pad(self.m2, x, y, landing)

    def add_via1_array_covering(self, landing_box, include_via2=False):
        """Create a centered terminal strap and its legal via arrays.

        A CNPDK MOS terminal is 0.34um wide, while one 0.26um Via1 with
        0.06um enclosure requires 0.38um. Therefore the original PCell M1
        must be widened locally instead of silently falling back to one Via.
        """
        key = (
            landing_box.left, landing_box.bottom,
            landing_box.right, landing_box.top,
            bool(include_via2),
        )
        if key in self._via1_array_keys:
            return 0
        self._via1_array_keys.add(key)
        via1_enclosure = self.u(VIA1_ENCLOSURE)
        via1_cut = self.u(VIA1_SIZE)
        via1_space = self.u(VIA1_SPACE)
        via2_enclosure = self.u(VIA2_ENCLOSURE)
        via2_cut = self.u(VIA2_SIZE)
        via2_space = self.u(VIA2_SPACE)
        minimum_landing = via1_cut + 2 * via1_enclosure
        if include_via2:
            minimum_landing = max(
                minimum_landing,
                via2_cut + 2 * via2_enclosure,
            )
        extension = self.u(TERMINAL_STRAP_END_EXTENSION)
        width = max(landing_box.width(), minimum_landing)
        height = max(landing_box.height(), minimum_landing)

        def cuts_for(length, cut, space, enclosure):
            usable = length - 2 * enclosure
            return max(1, (usable + space) // (cut + space))

        def maximum_cut_count(length):
            count = cuts_for(length, via1_cut, via1_space, via1_enclosure)
            if include_via2:
                count = max(
                    count,
                    cuts_for(length, via2_cut, via2_space, via2_enclosure),
                )
            return count

        # Source/drain are vertical; gate straps are horizontal. Only extend
        # the long axis if doing so actually enables one more legal cut.
        if landing_box.height() >= landing_box.width():
            if maximum_cut_count(height + 2 * extension) > maximum_cut_count(height):
                height += 2 * extension
        else:
            if maximum_cut_count(width + 2 * extension) > maximum_cut_count(width):
                width += 2 * extension

        center = bbox_center(landing_box)
        strap_left = center.x - width // 2
        strap_bottom = center.y - height // 2
        strap_box = pya.Box(
            strap_left, strap_bottom,
            strap_left + width, strap_bottom + height,
        )
        self.top_cell.shapes(self.m1).insert(strap_box)
        self.top_cell.shapes(self.m2).insert(strap_box)
        if include_via2:
            self.top_cell.shapes(self.m3).insert(strap_box)

        def insert_centered_array(layer, cut, space, enclosure, layer_name):
            usable_w = strap_box.width() - 2 * enclosure
            usable_h = strap_box.height() - 2 * enclosure
            cols = cuts_for(strap_box.width(), cut, space, enclosure)
            rows = cuts_for(strap_box.height(), cut, space, enclosure)
            total_w = cols * cut + max(0, cols - 1) * space
            total_h = rows * cut + max(0, rows - 1) * space
            if total_w > usable_w or total_h > usable_h:
                raise RuntimeError(
                    "MOS端口无法建立满足包围规则的{}落脚区".format(layer_name)
                )
            left = (strap_box.left + strap_box.right - total_w) // 2
            bottom = (strap_box.bottom + strap_box.top - total_h) // 2
            for row in range(rows):
                for col in range(cols):
                    x1 = left + col * (cut + space)
                    y1 = bottom + row * (cut + space)
                    self.top_cell.shapes(layer).insert(
                        pya.Box(x1, y1, x1 + cut, y1 + cut)
                    )
            return rows * cols

        via1_count = insert_centered_array(
            self.via1, via1_cut, via1_space, via1_enclosure, "Via1"
        )
        self.via1_cut_count += via1_count
        via2_count = 0
        if include_via2:
            via2_count = insert_centered_array(
                self.via2, via2_cut, via2_space, via2_enclosure, "Via2"
            )
            self.via2_count += via2_count
            self.terminal_via2_cut_count += via2_count
            self.source_drain_m3_stack_count += 1
        self.terminal_strap_count += 1
        self.terminal_strap_area_dbu2 += strap_box.area()
        if via1_count == 1 or (include_via2 and via2_count == 1):
            self.degraded_single_via_terminals += 1
        return via1_count

    def add_via2(self, x, y):
        """M2-Via2-M3，采用带签核裕量的独立Via2规则。"""
        landing = VIA2_SIZE + 2.0 * VIA2_ENCLOSURE
        self.pad(self.m2, x, y, landing)
        self.pad(self.via2, x, y, VIA2_SIZE)
        self.pad(self.m3, x, y, landing)
        self.via2_count += 1

    def add_m2_label(self, text, x, y):
        label = pya.Text(
            str(text),
            pya.Trans(self.u(x), self.u(y))
        )
        self.top_cell.shapes(self.m2_label).insert(label)

    def add_m3_label(self, text, x, y):
        label = pya.Text(
            str(text),
            pya.Trans(self.u(x), self.u(y))
        )
        self.top_cell.shapes(self.m3_label).insert(label)


# ======================================================================
# 4. 参考网表搜索与解析
# ======================================================================

def join_continuation_lines(text):
    result = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("+") and result:
            result[-1] = result[-1].rstrip() + " " + stripped[1:].strip()
        else:
            result.append(line)
    return result


def find_reference_netlist(layout_filename):
    directory = os.path.dirname(os.path.abspath(layout_filename))
    gds_base = os.path.splitext(os.path.basename(layout_filename))[0]

    candidates = []
    for name in os.listdir(directory):
        if name.lower().endswith("_reference.cir"):
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                candidates.append(path)

    if not candidates:
        raise RuntimeError(
            "当前GDS目录中没有找到“*_reference.cir”。\n\n"
            "请先把Virtuoso网表放到GDS目录，运行转换宏，再运行自动布局。"
        )

    # 优先选择和GDS同名的参考网表，否则选择最新文件
    exact_names = {
        (gds_base + "_reference.cir").lower(),
        (gds_base + ".cir").lower(),
    }
    exact = [
        path for path in candidates
        if os.path.basename(path).lower() in exact_names
    ]
    if exact:
        return max(exact, key=os.path.getmtime)
    return max(candidates, key=os.path.getmtime)


def read_subckts(lines):
    subckts = []
    current = None

    for raw_line in lines:
        line = raw_line.strip()
        start = re.match(
            r"^\.subckt\s+(\S+)(.*)$",
            line,
            re.IGNORECASE
        )
        if start:
            current = {
                "name": start.group(1),
                "pins": start.group(2).split(),
                "lines": [],
            }
            subckts.append(current)
            continue

        if re.match(r"^\.ends(?:\s+\S+)?", line, re.IGNORECASE):
            current = None
            continue

        if current is not None:
            current["lines"].append(raw_line)

    if not subckts:
        raise RuntimeError("参考网表中没有找到.SUBCKT。")
    return subckts


def detect_top_name(lines, subckts):
    header = re.compile(
        r"^\s*\*\s*Top\s+Cell\s*:\s*(\S+)",
        re.IGNORECASE
    )
    for line in lines:
        match = header.match(line)
        if match:
            return match.group(1)
    return subckts[-1]["name"]


def locate_model(tokens):
    for token in tokens:
        cleaned = token.strip().replace("$", "").strip("[]").upper()
        if cleaned in SUPPORTED_MODELS:
            return cleaned
    return None


def parse_device_line(line):
    stripped = line.strip()
    if not stripped or stripped.startswith("*") or stripped.startswith("."):
        return None

    tokens = stripped.split()
    name = tokens[0]
    prefix = name[0].upper()
    model = locate_model(tokens)

    if prefix in ("M", "R", "C") and model is None:
        raise RuntimeError(
            "遇到不支持或无法识别的器件模型：\n{}".format(line)
        )

    if prefix == "M":
        if len(tokens) < 6:
            raise RuntimeError("MOS器件行格式不完整：\n{}".format(line))
        return {
            "name": name,
            "kind": "NMOS" if model == MODEL_NMOS else "PMOS",
            "model": model,
            "nets": {
                "D": tokens[1],
                "G": tokens[2],
                "S": tokens[3],
                "B": tokens[4],
            },
            "w": um_parameter(tokens, "W", 1.0),
            "l": um_parameter(tokens, "L", 0.28),
            "nf": max(1, int(float(parameter_value(tokens, "NF", "1")))),
        }

    if prefix == "R":
        if len(tokens) < 4:
            raise RuntimeError("电阻器件行格式不完整：\n{}".format(line))
        return {
            "name": name,
            "kind": "RES",
            "model": model,
            "nets": {
                "P": tokens[1],
                "N": tokens[2],
            },
            "width": um_parameter(tokens, "W", 1.0),
            "length": um_parameter(tokens, "L", 10.0),
        }

    if prefix == "C":
        if len(tokens) < 4:
            raise RuntimeError("电容器件行格式不完整：\n{}".format(line))

        model_index = None
        for index, token in enumerate(tokens):
            cleaned = token.strip().replace("$", "").strip("[]").upper()
            if cleaned == model:
                model_index = index
                break

        capacitance_si = None
        for token in tokens[3:model_index]:
            try:
                capacitance_si = spice_value_to_float(token)
                break
            except ValueError:
                pass

        if capacitance_si is None:
            raise RuntimeError("MIM电容行中没有找到电容值：\n{}".format(line))

        capacitance_pf = capacitance_si * 1.0e12
        side = math.sqrt(max(capacitance_pf, 0.0) / DEFAULT_CAP_DENSITY)
        side = min(max(side, MIM_MIN_SIDE), MIM_MAX_SIDE)

        return {
            "name": name,
            "kind": "MIM",
            "model": model,
            "nets": {
                "PLUS": tokens[1],
                "MINUS": tokens[2],
            },
            "capacitance_pf": capacitance_pf,
            "length": side,
            "width": side,
        }

    # 第一版不允许静默忽略实际器件或子电路实例
    if prefix == "X":
        raise RuntimeError(
            "第一版暂不支持层次化子电路实例：\n{}".format(line)
        )
    return None


def parse_reference_netlist(path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        lines = join_continuation_lines(handle.read())

    subckts = read_subckts(lines)
    top_name = detect_top_name(lines, subckts)
    selected = None

    for subckt in subckts:
        if subckt["name"].lower() == top_name.lower():
            selected = subckt
            break
    if selected is None:
        selected = subckts[-1]
        top_name = selected["name"]

    devices = []
    for line in selected["lines"]:
        device = parse_device_line(line)
        if device is not None:
            devices.append(device)

    if not devices:
        raise RuntimeError("顶层.SUBCKT中没有找到受支持的器件。")

    pin_directions = {}
    for raw_line in selected["lines"]:
        line = raw_line.strip()
        if not re.match(r"^\*?\.PININFO\b", line, re.IGNORECASE):
            continue
        fields = re.sub(
            r"^\*?\.PININFO\s*",
            "",
            line,
            flags=re.IGNORECASE
        ).split()
        for field in fields:
            if ":" in field:
                pin, direction = field.rsplit(":", 1)
                pin_directions[pin] = direction.upper()

    return {
        "name": top_name,
        "pins": selected["pins"],
        "pin_directions": pin_directions,
        "devices": devices,
    }


# ======================================================================
# 5. PCell创建、端口提取与放置
# ======================================================================

def library_and_pcell(layout, pcell_name, parameters):
    library = pya.Library.library_by_name(LIBRARY_NAME)
    if library is None:
        directory = runtime_value("pcell_directory")
        loader = os.path.join(directory, "library.py") if directory else ""
        if loader and os.path.isfile(loader):
            if directory not in sys.path:
                sys.path.insert(0, directory)
            namespace = {"__file__": loader, "__name__": "cnpdk_batch_library"}
            with open(loader, "r", encoding="utf-8") as stream:
                exec(compile(stream.read(), loader, "exec"), namespace, namespace)
            library = pya.Library.library_by_name(LIBRARY_NAME)
    if library is None:
        raise RuntimeError(
            "没有找到CNPDK Library。\n"
            "请确认PCell目录中存在library.py以及全部器件PCell源文件。"
        )

    declaration = library.layout().pcell_declaration(pcell_name)
    if declaration is None:
        raise RuntimeError("CNPDK中没有找到PCell：{}".format(pcell_name))

    cell_index = layout.add_pcell_variant(
        library,
        declaration.id(),
        parameters
    )
    return layout.cell(cell_index)


def bbox_center(box):
    return pya.Point(
        (box.left + box.right) // 2,
        (box.bottom + box.top) // 2
    )


def transformed_box(box, transform):
    return box.transformed(transform)


def transformed_point(point, transform):
    return transform * point


def expanded_box(box, margin_dbu):
    return pya.Box(
        box.left - margin_dbu,
        box.bottom - margin_dbu,
        box.right + margin_dbu,
        box.top + margin_dbu
    )


def text_position(shape):
    text = shape.text
    return text.trans.disp


def shape_boxes(cell, layer_index):
    boxes = []
    for shape in cell.shapes(layer_index).each():
        if shape.is_box() or shape.is_polygon() or shape.is_path():
            boxes.append(shape.bbox())
    return boxes


def _rectangular_union(first, second):
    """Merge touching boxes only when their exact union remains rectangular."""
    if (
        first.right < second.left or second.right < first.left
        or first.top < second.bottom or second.top < first.bottom
    ):
        return None
    union = pya.Box(
        min(first.left, second.left), min(first.bottom, second.bottom),
        max(first.right, second.right), max(first.top, second.top),
    )
    overlap_w = max(0, min(first.right, second.right) - max(first.left, second.left))
    overlap_h = max(0, min(first.top, second.top) - max(first.bottom, second.bottom))
    exact_area = first.area() + second.area() - overlap_w * overlap_h
    return union if union.area() == exact_area else None


def merged_rectangular_boxes(boxes):
    """Reconstruct full rectangular M1 straps from fragmented PCell shapes."""
    result = list(boxes)
    changed = True
    while changed:
        changed = False
        for first_index in range(len(result)):
            for second_index in range(first_index + 1, len(result)):
                merged = _rectangular_union(result[first_index], result[second_index])
                if merged is None:
                    continue
                result[first_index] = merged
                del result[second_index]
                changed = True
                break
            if changed:
                break
    return result


def label_points(cell, layer_index):
    result = []
    for shape in cell.shapes(layer_index).each():
        if shape.is_text():
            result.append((shape.text.string, text_position(shape)))
    return result


def squared_distance_to_box(point, box):
    if point.x < box.left:
        dx = box.left - point.x
    elif point.x > box.right:
        dx = point.x - box.right
    else:
        dx = 0

    if point.y < box.bottom:
        dy = box.bottom - point.y
    elif point.y > box.top:
        dy = point.y - box.top
    else:
        dy = 0
    return dx * dx + dy * dy


def nearest_box_center(point, boxes):
    if not boxes:
        return point
    nearest = min(
        boxes,
        key=lambda box: squared_distance_to_box(point, box)
    )
    return bbox_center(nearest)


def extract_mos_local_ports(layout, cell):
    """从PCell标签定位D/G/S，并把G投影到最近的M1 landing。"""
    m1_index = layout.layer(L_METAL1)
    m1_label_index = layout.layer(L_METAL1_LABEL)
    poly_label_index = layout.layer(L_POLY_LABEL)

    metal_boxes = shape_boxes(cell, m1_index)
    labels = (
        label_points(cell, m1_label_index)
        + label_points(cell, poly_label_index)
    )

    ports = defaultdict(list)
    for name, point in labels:
        upper = name.upper()
        if upper.startswith("D"):
            terminal = "D"
        elif upper.startswith("S"):
            terminal = "S"
        elif upper.startswith("G"):
            terminal = "G"
        else:
            continue
        ports[terminal].append(nearest_box_center(point, metal_boxes))

    for terminal in ("D", "G", "S"):
        if not ports[terminal]:
            raise RuntimeError(
                "{}缺少可识别的{}端口。"
                "自动布局实例化MOS时必须启用add_labels。".format(
                    cell.name, terminal
                )
            )
    return ports


def extract_resistor_local_ports(layout, cell):
    m1_index = layout.layer(L_METAL1)
    boxes = sorted(shape_boxes(cell, m1_index), key=lambda box: box.left)
    if len(boxes) < 2:
        raise RuntimeError("{}没有找到两个M1电阻端口。".format(cell.name))
    return {
        "P": [bbox_center(boxes[0])],
        "N": [bbox_center(boxes[-1])],
    }


def extract_mim_local_ports(layout, cell):
    m2_index = layout.layer(L_METAL2)
    m3_index = layout.layer(L_METAL3)
    m2_boxes = shape_boxes(cell, m2_index)
    m3_boxes = shape_boxes(cell, m3_index)
    if not m2_boxes or not m3_boxes:
        raise RuntimeError("{}缺少M2或M3电容端口。".format(cell.name))

    bottom = max(m2_boxes, key=lambda box: box.area())
    top = max(m3_boxes, key=lambda box: box.area())

    # MINUS从M2底板右侧引出；PLUS从已有M3 landing上边缘引出。
    # PLUS不得在CapMk内部新增普通Via2。
    minus = pya.Point(bottom.right, (bottom.bottom + bottom.top) // 2)
    plus = pya.Point((top.left + top.right) // 2, top.top)
    return {
        "PLUS": [plus],
        "MINUS": [minus],
    }


def create_device_cells(layout, circuit):
    records = []
    for device in circuit["devices"]:
        kind = device["kind"]

        if kind == "NMOS":
            cell = library_and_pcell(
                layout,
                PCELL_NMOS,
                {
                    "w": device["w"],
                    "l": device["l"],
                    "nf": device["nf"],
                    "gate_contact_position": 1,  # Top
                    "add_labels": True,
                }
            )
            ports = extract_mos_local_ports(layout, cell)

        elif kind == "PMOS":
            cell = library_and_pcell(
                layout,
                PCELL_PMOS,
                {
                    "w": device["w"],
                    "l": device["l"],
                    "nf": device["nf"],
                    "gate_contact_position": 2,  # Bottom
                    "add_labels": True,
                }
            )
            ports = extract_mos_local_ports(layout, cell)

        elif kind == "RES":
            cell = library_and_pcell(
                layout,
                PCELL_RESISTOR,
                {
                    "length": device["length"],
                    "width": device["width"],
                    "sheet_resistance": DEFAULT_SHEET_RESISTANCE,
                }
            )
            ports = extract_resistor_local_ports(layout, cell)

        elif kind == "MIM":
            cell = library_and_pcell(
                layout,
                PCELL_MIM,
                {
                    "length": device["length"],
                    "width": device["width"],
                    "cap_density": DEFAULT_CAP_DENSITY,
                }
            )
            ports = extract_mim_local_ports(layout, cell)

        else:
            raise RuntimeError("不支持的器件类型：{}".format(kind))

        records.append({
            "device": device,
            "cell": cell,
            "local_ports": ports,
            "local_m1_boxes": merged_rectangular_boxes(
                shape_boxes(cell, layout.layer(L_METAL1))
            ),
            "transform": None,
            "world_ports": defaultdict(list),
            "world_m1_boxes": [],
            "bbox": None,
            "keepout": None,
            "guard": None,
            "footprint_bbox": None,
        })
    return records


def place_instance(top_cell, cell, transform):
    instance = pya.CellInstArray(cell.cell_index(), transform)
    top_cell.insert(instance)
    return instance


def make_guard(layout, mos_cell, ring_type):
    box = mos_cell.bbox()
    dbu = layout.dbu
    inner_width = box.width() * dbu + 2.0 * GUARDRING_CLEARANCE
    inner_height = box.height() * dbu + 2.0 * GUARDRING_CLEARANCE

    guard_cell = library_and_pcell(
        layout,
        PCELL_GUARDRING,
        {
            "ring_type": ring_type,
            "inner_width": inner_width,
            "inner_height": inner_height,
        }
    )
    return guard_cell, inner_width, inner_height


def row_dimensions(items):
    if not items:
        return 0, 0
    total_width = sum(item["guard_cell"].bbox().width() for item in items)
    total_width += max(0, len(items) - 1) * items[0]["space_dbu"]
    max_height = max(item["guard_cell"].bbox().height() for item in items)
    return total_width, max_height


def place_mos_rows(layout, top_cell, records, channel_height_um):
    dbu = layout.dbu
    space_dbu = int(round(DEVICE_MIN_SPACE / dbu))

    p_items = []
    n_items = []

    for record in records:
        kind = record["device"]["kind"]
        if kind not in ("PMOS", "NMOS"):
            continue

        ring_type = 0 if kind == "PMOS" else 1
        guard_cell, inner_w, inner_h = make_guard(
            layout, record["cell"], ring_type
        )
        item = {
            "record": record,
            "guard_cell": guard_cell,
            "inner_width": inner_w,
            "inner_height": inner_h,
            "space_dbu": space_dbu,
        }
        if kind == "PMOS":
            p_items.append(item)
        else:
            n_items.append(item)

    p_width, p_height = row_dimensions(p_items)
    n_width, n_height = row_dimensions(n_items)
    group_width = max(p_width, n_width, int(round(2.0 / dbu)))

    channel_dbu = int(round(channel_height_um / dbu))
    n_center_y = -(channel_dbu + n_height) // 2
    p_center_y = +(channel_dbu + p_height) // 2

    for items, row_width, center_y, kind in (
        (p_items, p_width, p_center_y, "PMOS"),
        (n_items, n_width, n_center_y, "NMOS"),
    ):
        cursor_x = -row_width // 2

        for item in items:
            record = item["record"]
            guard_cell = item["guard_cell"]
            guard_bbox = guard_cell.bbox()

            guard_center_x = (
                cursor_x
                - guard_bbox.left
                + guard_bbox.width() // 2
            )
            guard_center_y = center_y
            guard_trans = pya.Trans(guard_center_x, guard_center_y)
            place_instance(top_cell, guard_cell, guard_trans)

            device_box = record["cell"].bbox()
            device_center = bbox_center(device_box)
            device_trans = pya.Trans(
                guard_center_x - device_center.x,
                guard_center_y - device_center.y
            )
            place_instance(top_cell, record["cell"], device_trans)

            record["transform"] = device_trans
            record["bbox"] = transformed_box(device_box, device_trans)
            world_guard_box = transformed_box(guard_bbox, guard_trans)
            record["footprint_bbox"] = world_guard_box
            record["keepout"] = expanded_box(
                world_guard_box,
                int(round(MOS_KEEP_OUT / dbu))
            )
            record["world_m1_boxes"] = [
                transformed_box(box, device_trans)
                for box in record["local_m1_boxes"]
            ]

            for terminal, local_points in record["local_ports"].items():
                for point in local_points:
                    record["world_ports"][terminal].append(
                        transformed_point(point, device_trans)
                    )

            # PMOS Guardring朝左侧VDD轨引出，NMOS朝右侧VSS轨引出。
            ring_centerline_offset = (
                0.5 * item["inner_width"] + 0.5 * 0.52
            )
            if kind == "PMOS":
                body_local = pya.Point(
                    -int(round(ring_centerline_offset / dbu)),
                    0
                )
            else:
                body_local = pya.Point(
                    int(round(ring_centerline_offset / dbu)),
                    0
                )

            record["guard"] = {
                "cell": guard_cell,
                "transform": guard_trans,
                "port": transformed_point(body_local, guard_trans),
                "net": record["device"]["nets"]["B"],
            }

            cursor_x += guard_bbox.width() + space_dbu

    return group_width


def _passive_margin_um(record):
    return MIM_KEEP_OUT if record["device"]["kind"] == "MIM" else RES_KEEP_OUT


def _effective_passive_gap(records, circuit):
    """Size a legal core-side M3 corridor from passive-net demand."""
    del circuit
    passive_nets = set()
    for record in records:
        nets = set(record["device"]["nets"].values())
        if record["device"]["kind"] in ("RES", "MIM"):
            passive_nets.update(nets)
    # 即使某网络只连接两个无源端子，当前通用路由仍会将它
    # 引到核心侧轨道，因此通道容量必须按全部无源网络计算。
    required_tracks = max(1, len(passive_nets))
    # 物理器件间距必须同时容纳MOS Keep-Out、无源Keep-Out与
    # 每个交叉网络的独立M3轨道。安全需求不能被AI计划值压低。
    demand_gap = (
        MOS_KEEP_OUT + MIM_KEEP_OUT
        + (required_tracks + 1) * ROUTING_PITCH
    )
    demand_gap = max(2.80, demand_gap)
    return demand_gap if ADAPTIVE_PASSIVE_GAP else max(PASSIVE_REGION_GAP, demand_gap)


def _passive_rotation_options(record):
    if record["device"]["kind"] == "RES":
        # 当前端口逃逸器将无源端子水平引向同一外侧。
        # R0横向电阻的P/N端口共y，两条M2必然重叠；R90
        # 使两端分属不同y轨道。在引入通用dogleg布线前，
        # 将R0视为不可布候选，而不是生成后再依赖LVS淘汰。
        return (pya.Trans.R90,)
    return (pya.Trans.R0,)


def _orientation_sets(passive):
    choices = [[]]
    for record in passive:
        next_choices = []
        for prefix in choices:
            for rotation in _passive_rotation_options(record):
                next_choices.append(prefix + [rotation])
        choices = next_choices[:32]
    return choices


def _candidate_passive_transforms(layout, current, passive, rotations, mode, gap_um):
    boxes = [
        record["cell"].bbox().transformed(pya.Trans(rotation, 0, 0))
        for record, rotation in zip(passive, rotations)
    ]
    gap = int(round(gap_um / layout.dbu))
    pair_spaces = []
    for first, second in zip(passive, passive[1:]):
        spacing_um = max(
            DEVICE_MIN_SPACE,
            _passive_margin_um(first) + _passive_margin_um(second),
        )
        pair_spaces.append(int(round(spacing_um / layout.dbu)))
    transforms = []
    center_y = (current.bottom + current.top) // 2

    if mode == "ROW":
        cursor_x = current.left - gap if PASSIVE_SIDE == "LEFT" else current.right + gap
        for index, (record, rotation, box) in enumerate(zip(passive, rotations, boxes)):
            x_shift = cursor_x - box.right if PASSIVE_SIDE == "LEFT" else cursor_x - box.left
            y_shift = center_y - (box.bottom + box.top) // 2
            transforms.append(pya.Trans(rotation, x_shift, y_shift))
            if index < len(pair_spaces):
                step = box.width() + pair_spaces[index]
                cursor_x += -step if PASSIVE_SIDE == "LEFT" else step
    else:
        total_height = sum(box.height() for box in boxes) + sum(pair_spaces)
        cursor_top = center_y + total_height // 2
        anchor_x = current.left - gap if PASSIVE_SIDE == "LEFT" else current.right + gap
        for index, (record, rotation, box) in enumerate(zip(passive, rotations, boxes)):
            x_shift = anchor_x - box.right if PASSIVE_SIDE == "LEFT" else anchor_x - box.left
            y_shift = cursor_top - box.top
            transforms.append(pya.Trans(rotation, x_shift, y_shift))
            if index < len(pair_spaces):
                cursor_top -= box.height() + pair_spaces[index]
    return transforms


def _passive_candidate_cost(layout, current, passive, transforms, records):
    placed_boxes = [
        transformed_box(record["cell"].bbox(), trans)
        for record, trans in zip(passive, transforms)
    ]
    left = min([current.left] + [box.left for box in placed_boxes])
    right = max([current.right] + [box.right for box in placed_boxes])
    bottom = min([current.bottom] + [box.bottom for box in placed_boxes])
    top = max([current.top] + [box.top for box in placed_boxes])
    width_um = (right - left) * layout.dbu
    height_um = (top - bottom) * layout.dbu
    area_cost = width_um * height_um
    aspect = max(width_um / max(height_um, 1e-9), height_um / max(width_um, 1e-9))

    anchors = defaultdict(list)
    for record in records:
        if record in passive or record.get("bbox") is None:
            continue
        center = bbox_center(record["bbox"])
        for net in record["device"]["nets"].values():
            anchors[net].append(center)
    connection_um = 0.0
    for record, trans in zip(passive, transforms):
        for terminal, points in record["local_ports"].items():
            net = record["device"]["nets"].get(terminal)
            if not net or not anchors.get(net):
                continue
            point = transformed_point(points[0], trans)
            connection_um += min(
                abs(point.x - anchor.x) + abs(point.y - anchor.y)
                for anchor in anchors[net]
            ) * layout.dbu
    return area_cost + 0.25 * connection_um + 5.0 * max(0.0, aspect - 1.0)


def place_passives(layout, top_cell, records, circuit, channel_height_um):
    """Connection-aware two-dimensional passive packing and legalization."""
    del channel_height_um  # The legal packer derives placement from the core bbox.
    global EFFECTIVE_PASSIVE_GAP, PASSIVE_PACK_MODE_USED
    passive = [
        record for record in records
        if record["device"]["kind"] in ("RES", "MIM")
    ]
    if not passive:
        PASSIVE_PACK_MODE_USED = "NONE"
        return
    if PASSIVE_ORDER_POLICY == "RES_NEAR_CORE":
        passive.sort(key=lambda item: 0 if item["device"]["kind"] == "RES" else 1)

    current = top_cell.bbox()
    EFFECTIVE_PASSIVE_GAP = _effective_passive_gap(records, circuit)
    # 多个无源器件使用单列宏单元簇；ROW模式的端口向外逃逸
    # 会穿过相邻无源器件，在引入通用迷宫布线器前不应启用。
    if len(passive) > 1:
        modes = ("COLUMN",)
    else:
        modes = ("ROW", "COLUMN") if PASSIVE_PACK_MODE == "AUTO" else (PASSIVE_PACK_MODE,)
    candidates = []
    for rotations in _orientation_sets(passive):
        for mode in modes:
            transforms = _candidate_passive_transforms(
                layout, current, passive, rotations, mode, EFFECTIVE_PASSIVE_GAP
            )
            candidates.append((
                _passive_candidate_cost(layout, current, passive, transforms, records),
                mode, transforms,
            ))
    _, PASSIVE_PACK_MODE_USED, selected = min(candidates, key=lambda item: item[0])

    for record, trans in zip(passive, selected):
        place_instance(top_cell, record["cell"], trans)
        record["transform"] = trans
        record["bbox"] = transformed_box(record["cell"].bbox(), trans)
        record["footprint_bbox"] = record["bbox"]
        record["keepout"] = expanded_box(
            record["bbox"],
            int(round(_passive_margin_um(record) / layout.dbu))
        )
        record["world_m1_boxes"] = [
            transformed_box(box, trans) for box in record["local_m1_boxes"]
        ]
        for terminal, local_points in record["local_ports"].items():
            for point in local_points:
                record["world_ports"][terminal].append(
                    transformed_point(point, trans)
                )


# ======================================================================
# 6. 网络收集与M2/M3曼哈顿布线
# ======================================================================

def is_vdd_net(name):
    upper = name.upper()
    return (
        upper in ("VDD", "AVDD", "DVDD", "VCC", "VPWR")
        or upper.endswith("VDD")
    )


def is_vss_net(name):
    upper = name.upper()
    return (
        upper in ("VSS", "AVSS", "DVSS", "GND", "VGND", "VNB")
        or upper.endswith("VSS")
        or upper.endswith("GND")
    )


def collect_net_accesses(records):
    accesses = defaultdict(list)

    for record in records:
        device = record["device"]
        kind = device["kind"]

        if kind in ("NMOS", "PMOS"):
            for terminal in ("D", "G", "S"):
                net = device["nets"][terminal]
                for point in record["world_ports"][terminal]:
                    accesses[net].append({
                        "point": point,
                        "layer": "M1",
                        "owner": device["name"],
                        "terminal": terminal,
                        "record": record,
                        "strategy": "MOS",
                        "landing_box": min(
                            record["world_m1_boxes"],
                            key=lambda box: squared_distance_to_box(point, box)
                        ) if record["world_m1_boxes"] else None,
                    })

            guard = record["guard"]
            accesses[guard["net"]].append({
                "point": guard["port"],
                "layer": "M1",
                "owner": device["name"] + "_GUARDRING",
                "terminal": "B",
                "record": record,
                "strategy": "GUARD",
            })

        elif kind == "RES":
            for terminal in ("P", "N"):
                net = device["nets"][terminal]
                for point in record["world_ports"][terminal]:
                    accesses[net].append({
                        "point": point,
                        "layer": "M1",
                        "owner": device["name"],
                        "terminal": terminal,
                        "record": record,
                        "strategy": "RES",
                    })

        elif kind == "MIM":
            for terminal, layer in (("PLUS", "M3"), ("MINUS", "M2")):
                net = device["nets"][terminal]
                for point in record["world_ports"][terminal]:
                    accesses[net].append({
                        "point": point,
                        "layer": layer,
                        "owner": device["name"],
                        "terminal": terminal,
                        "record": record,
                        "strategy": (
                            "MIM_PLUS"
                            if terminal == "PLUS"
                            else "MIM_MINUS"
                        ),
                    })

    return accesses


def unique_track_x(preferred_x, used_tracks, direction=1):
    candidate = snap_um(preferred_x)
    step = ROUTING_PITCH if direction >= 0 else -ROUTING_PITCH
    while any(abs(candidate - used) < ROUTING_PITCH - 1.0e-9
              for used in used_tracks):
        candidate += step
    used_tracks.append(candidate)
    return candidate


def reserve_outward_track(preferred_x, used_tracks, direction):
    """向版图外侧寻找不与已有M3轨重合的轨道。"""
    candidate = snap_um(preferred_x)
    step = ROUTING_PITCH if direction >= 0 else -ROUTING_PITCH
    while any(abs(candidate - used) < ROUTING_PITCH - 1.0e-9
              for used in used_tracks):
        candidate += step
    used_tracks.append(candidate)
    return candidate


def keepout_um(geometry, access):
    box = access["record"]["keepout"]
    return {
        "left": geometry.um(box.left),
        "right": geometry.um(box.right),
        "bottom": geometry.um(box.bottom),
        "top": geometry.um(box.top),
    }


def access_to_m3_escape(geometry, access, used_tracks):
    """在器件自己的Keep-Out内完成最短逃逸，并在区外返回M3轨道点。

    返回(track_x, start_y)。之后只能沿M3竖向走到公共M2通道。
    """
    point = access["point"]
    x = geometry.um(point.x)
    y = geometry.um(point.y)
    strategy = access["strategy"]
    bounds = keepout_um(geometry, access)

    if strategy in ("MOS", "GUARD"):
        track_x = unique_track_x(x, used_tracks)
        if strategy == "MOS" and access.get("landing_box") is not None:
            is_source_drain = access.get("terminal") in ("D", "S")
            geometry.add_via1_array_covering(
                access["landing_box"], include_via2=is_source_drain
            )
        else:
            is_source_drain = False
            geometry.add_via1(x, y)
        geometry.horizontal(geometry.m2, y, x, track_x)
        # D/S的局部M3 strap已通过阵列换层。若全局竖轨
        # 恰好与端口同x，禁止再在中心叠加单颗Via2，
        # 否则会与阵列中的切孔违反Via2间距。
        if is_source_drain and abs(track_x - x) <= 1.0e-9:
            return track_x, y
        geometry.add_via2(track_x, y)
        return track_x, y

    if strategy == "RES":
        record = access["record"]
        outer_x = record["escape_track_x_by_terminal"][access["terminal"]]
        geometry.allowed_protected_record_id = id(record)
        try:
            geometry.add_via1(x, y)
            geometry.horizontal(geometry.m2, y, x, outer_x)
            geometry.add_via2(outer_x, y)
        finally:
            geometry.allowed_protected_record_id = None
        return finish_passive_bypass(geometry, access, outer_x, y)

    if strategy == "MIM_MINUS":
        # 底板自身的连续M2属于mim_bottom；在1.20um Keep-Out外换层。
        record = access["record"]
        outer_x = record["escape_track_x_by_terminal"][access["terminal"]]
        geometry.allowed_protected_record_id = id(record)
        try:
            geometry.horizontal(geometry.m2, y, x, outer_x)
            geometry.add_via2(outer_x, y)
        finally:
            geometry.allowed_protected_record_id = None
        return finish_passive_bypass(geometry, access, outer_x, y)

    if strategy == "MIM_PLUS":
        # 上极板先用M3到达簇外安全网关，在网关处转M2。
        # 水平M2可安全横跨其他网络的竖向M3，到达自己的
        # outer track后再转回M3。这使安全性不再依赖网名排序。
        record = access["record"]
        outer_x = record["escape_track_x_by_terminal"][access["terminal"]]
        gateway_x = record["mim_plus_gateway_x"]
        geometry.allowed_protected_record_id = id(record)
        try:
            geometry.horizontal(geometry.m3, y, x, gateway_x)
        finally:
            geometry.allowed_protected_record_id = None
        geometry.add_via2(gateway_x, y)
        geometry.horizontal(geometry.m2, y, gateway_x, outer_x)
        geometry.add_via2(outer_x, y)
        return finish_passive_bypass(geometry, access, outer_x, y)

    raise RuntimeError("未知端口逃逸策略：{}".format(strategy))


def finish_passive_bypass(geometry, access, outer_x, start_y):
    """在整个无源器件簇外完成绕行，返回靠MOS一侧的M3轨道。"""
    record = access["record"]
    terminal = access["terminal"]
    inner_x = record["inner_track_x_by_terminal"][terminal]
    bypass_y = record["bypass_y_by_terminal"][terminal]
    geometry.vertical(geometry.m3, outer_x, start_y, bypass_y)
    geometry.add_via2(outer_x, bypass_y)
    geometry.horizontal(geometry.m2, bypass_y, outer_x, inner_x)
    geometry.add_via2(inner_x, bypass_y)
    return inner_x, bypass_y


def choose_pin_sides(pins, directions):
    sides = {}
    remaining_index = 0

    for pin in pins:
        upper = pin.upper()
        direction = directions.get(pin, "")
        if is_vdd_net(pin):
            sides[pin] = "LEFT"
        elif is_vss_net(pin):
            sides[pin] = "RIGHT"
        elif upper == "IN" or direction == "I":
            sides[pin] = "TOP"
        elif upper == "OUT" or direction == "O":
            sides[pin] = "BOTTOM"
        else:
            sides[pin] = "TOP" if remaining_index % 2 == 0 else "BOTTOM"
            remaining_index += 1
    return sides


def route_access_to_power(
    geometry,
    access,
    rail_x,
    is_vdd,
    used_tracks,
    vdd_corridor_y,
    vss_corridor_y
):
    """端口先接入M3，再从全局安全走廊连接左右电源轨。"""
    track_x, start_y = access_to_m3_escape(
        geometry,
        access,
        used_tracks
    )
    escape_y = vdd_corridor_y if is_vdd else vss_corridor_y

    geometry.vertical(geometry.m3, track_x, start_y, escape_y)
    geometry.add_via2(track_x, escape_y)
    geometry.horizontal(geometry.m2, escape_y, track_x, rail_x)
    geometry.add_via2(rail_x, escape_y)


def signal_track_positions(signal_nets, accesses, dbu):
    positions = {}
    if not signal_nets:
        return positions
    start_y = -0.5 * (len(signal_nets) - 1) * ROUTING_PITCH
    # Assign safe central M2 tracks in the same vertical order as the terminal
    # medians. This preserves the channel topology but removes avoidable
    # crossovers and long vertical detours caused by alphabetical net order.
    def median_access_y(net):
        values = sorted(
            float(item["point"].y) * dbu
            for item in accesses.get(net, [])
        )
        if not values:
            return 0.0
        return values[len(values) // 2]

    ordered_nets = sorted(signal_nets, key=lambda net: (median_access_y(net), net.upper()))
    for index, net in enumerate(ordered_nets):
        positions[net] = start_y + index * ROUTING_PITCH
    if REPAIR_AFFECTED_NETS:
        bottom = min(positions.values())
        top = max(positions.values())
        offset = max(1, REPAIR_ATTEMPT) * ROUTING_PITCH
        for net in signal_nets:
            if net not in REPAIR_AFFECTED_NETS:
                continue
            if net.upper() == "OUT":
                bottom -= offset
                positions[net] = bottom
            else:
                top += offset
                positions[net] = top
    return positions


def route_layout(layout, top_cell, circuit, records):
    geometry = Geometry(layout, top_cell)
    geometry.set_protected_regions(records)

    content_box = top_cell.bbox()
    content_left = geometry.um(content_box.left)
    content_right = geometry.um(content_box.right)
    content_bottom = geometry.um(content_box.bottom)
    content_top = geometry.um(content_box.top)

    all_keepouts = [
        record["keepout"] for record in records
        if record["keepout"] is not None
    ]
    keepout_left = min(
        [geometry.um(box.left) for box in all_keepouts] or [content_left]
    )
    keepout_right = max(
        [geometry.um(box.right) for box in all_keepouts] or [content_right]
    )
    keepout_bottom = min(
        [geometry.um(box.bottom) for box in all_keepouts] or [content_bottom]
    )
    keepout_top = max(
        [geometry.um(box.top) for box in all_keepouts] or [content_top]
    )
    # 这两条走廊是相对Keep-Out边界的安全偏移，不能再向
    # 全局0.80um原点网格取整；取整最多会回移0.40um并重新
    # 侵入无源器件Keep-Out。
    vdd_corridor_y = round(keepout_top + 0.5 * ROUTING_PITCH, 6)
    vss_corridor_y = round(keepout_bottom - 0.5 * ROUTING_PITCH, 6)
    bottom_boundary = min(
        content_bottom - OUTER_MARGIN,
        vss_corridor_y - OUTER_MARGIN
    )
    top_boundary = max(
        content_top + OUTER_MARGIN,
        vdd_corridor_y + OUTER_MARGIN
    )

    # 无源器件是宏单元级硬障碍。端子先到簇外侧M3，再从整个
    # 无源簇的上/下边界绕行，最后回到簇与MOS之间的M3通道。
    mos_left = min(
        [
            geometry.um(record["keepout"].left)
            for record in records
            if record["device"]["kind"] in ("NMOS", "PMOS")
        ] or [content_left]
    )
    mos_right = max(
        [
            geometry.um(record["keepout"].right)
            for record in records
            if record["device"]["kind"] in ("NMOS", "PMOS")
        ] or [content_right]
    )
    passive_records = [
        record for record in records
        if record["device"]["kind"] in ("RES", "MIM")
    ]
    reserved_passive_tracks = []
    passive_cluster = None
    passive_bypass_track_count = 0
    if passive_records:
        cluster_left = min(geometry.um(r["keepout"].left) for r in passive_records)
        cluster_right = max(geometry.um(r["keepout"].right) for r in passive_records)
        cluster_bottom = min(geometry.um(r["keepout"].bottom) for r in passive_records)
        cluster_top = max(geometry.um(r["keepout"].top) for r in passive_records)
        passive_cluster = {
            "left": cluster_left, "right": cluster_right,
            "bottom": cluster_bottom, "top": cluster_top,
        }
        direction = -1 if PASSIVE_SIDE == "LEFT" else 1
        passive_nets = sorted({
            net for record in passive_records
            for net in record["device"]["nets"].values()
        })
        outer_by_net = {}
        inner_by_net = {}
        bypass_y_by_net = {}
        # Gateway与Keep-Out边界保持1 pitch，第一条outer track
        # 再多一个pitch，使同y上的两个Via2保持0.80um中心距。
        gateway_x = round(
            cluster_left - ROUTING_PITCH
            if direction < 0 else cluster_right + ROUTING_PITCH,
            6,
        )
        for index, net in enumerate(passive_nets):
            outer_anchor = (
                cluster_left - (index + 2) * ROUTING_PITCH
                if direction < 0 else
                cluster_right + (index + 2) * ROUTING_PITCH
            )
            # 相对Keep-Out边界保持完整pitch，不向全局原点取整，
            # 否则取整可能把轨道推回障碍区。
            outer_by_net[net] = round(outer_anchor, 6)
            # 内侧轨道从无源簇边界向MOS方向排列。
            inner_anchor = (
                cluster_right + (index + 1) * ROUTING_PITCH
                if direction < 0 else
                cluster_left - (index + 1) * ROUTING_PITCH
            )
            inner_by_net[net] = round(inner_anchor, 6)
            if index % 2 == 0:
                bypass_y_by_net[net] = round(
                    cluster_top + (index // 2 + 1) * ROUTING_PITCH
                , 6)
            else:
                bypass_y_by_net[net] = round(
                    cluster_bottom - (index // 2 + 1) * ROUTING_PITCH
                , 6)
        reserved_passive_tracks.extend(outer_by_net.values())
        reserved_passive_tracks.extend(inner_by_net.values())
        passive_bypass_track_count = len(passive_nets)

        for record in passive_records:
            terminals = ("P", "N") if record["device"]["kind"] == "RES" else ("PLUS", "MINUS")
            record["escape_track_x_by_terminal"] = {}
            record["inner_track_x_by_terminal"] = {}
            record["bypass_y_by_terminal"] = {}
            if record["device"]["kind"] == "MIM":
                record["mim_plus_gateway_x"] = gateway_x
            for terminal in terminals:
                net = record["device"]["nets"][terminal]
                record["escape_track_x_by_terminal"][terminal] = outer_by_net[net]
                record["inner_track_x_by_terminal"][terminal] = inner_by_net[net]
                record["bypass_y_by_terminal"][terminal] = bypass_y_by_net[net]

    # 电源轨放在最外侧信号轨之外两个routing pitch，既保持紧凑，
    # 也保证1.0um宽电源轨与0.38um信号轨满足M3间距。
    left_anchor = min([keepout_left] + reserved_passive_tracks)
    right_anchor = max([keepout_right] + reserved_passive_tracks)
    vdd_x = snap_um(left_anchor - 2.0 * ROUTING_PITCH)
    vss_x = snap_um(right_anchor + 2.0 * ROUTING_PITCH)

    geometry.active_net = "__POWER_RAILS__"
    geometry.vertical(
        geometry.m3,
        vdd_x,
        bottom_boundary,
        top_boundary,
        POWER_RAIL_WIDTH
    )
    geometry.vertical(
        geometry.m3,
        vss_x,
        bottom_boundary,
        top_boundary,
        POWER_RAIL_WIDTH
    )

    accesses = collect_net_accesses(records)

    pin_sides = choose_pin_sides(
        circuit["pins"],
        circuit.get("pin_directions", {})
    )
    pin_set = set(circuit["pins"])

    # 非电源网络采用位于MOS两行之间的独立M2横向轨道
    signal_nets = [
        net for net in accesses.keys()
        if not is_vdd_net(net) and not is_vss_net(net)
    ]
    for pin in circuit["pins"]:
        if (
            not is_vdd_net(pin)
            and not is_vss_net(pin)
            and pin not in signal_nets
        ):
            signal_nets.append(pin)

    signal_nets.sort(
        key=lambda net: (
            0 if net.upper() == "IN" else
            1 if net.upper() == "OUT" else
            2,
            net.upper()
        )
    )

    track_y_by_net = signal_track_positions(signal_nets, accesses, layout.dbu)

    used_vertical_tracks = list(reserved_passive_tracks)

    # 普通信号轨采用0.80um中心距，但1.0um宽电源轨仍需要
    # 0.97um中心距。加入虚拟障碍点，使相邻轨被拒绝，
    # 下一条可用轨自然落到更外侧。
    rail_guard_offset = (
        M3_POWER_SIGNAL_CENTER_SPACE - ROUTING_PITCH + 0.01
    )
    for rail_x in (vdd_x, vss_x):
        used_vertical_tracks.extend([
            rail_x - rail_guard_offset,
            rail_x,
            rail_x + rail_guard_offset,
        ])
    signal_pin_count = 0

    # 电源网络：先逃离器件Keep-Out，再以M2横线连接左右M3轨。
    for net, net_accesses in accesses.items():
        if not (is_vdd_net(net) or is_vss_net(net)):
            continue

        geometry.active_net = net
        rail_x = vdd_x if is_vdd_net(net) else vss_x
        for access in net_accesses:
            route_access_to_power(
                geometry,
                access,
                rail_x,
                is_vdd_net(net),
                used_vertical_tracks,
                vdd_corridor_y,
                vss_corridor_y
            )

    # 普通信号网络：每个网络一条M2横线，每个端口一条M3竖线
    for net in signal_nets:
        geometry.active_net = net
        track_y = track_y_by_net[net]
        net_tracks = []

        for access in accesses.get(net, []):
            track_x, point_y = access_to_m3_escape(
                geometry,
                access,
                used_vertical_tracks
            )
            geometry.vertical(geometry.m3, track_x, point_y, track_y)
            geometry.add_via2(track_x, track_y)
            net_tracks.append(track_x)

        # 普通顶层端口在上/下边界使用M3；与中央M2轨通过Via2连接。
        pin_x = None
        side = None
        if net in pin_set:
            side = pin_sides.get(net, "TOP")
            exterior_offset = 2.0 * ROUTING_PITCH
            # 所有信号Pin的M3竖轨都放在无源器件簇的反侧。
            # v0.4.1按TOP/BOTTOM分别从VDD/VSS侧选x，导致其中一类
            # Pin位于无源簇外侧，公共M2主干必然穿过R/C。
            if not passive_records and side == "BOTTOM":
                preferred = (
                    vss_x - exterior_offset
                    - signal_pin_count * ROUTING_PITCH
                )
                direction = -1
            elif passive_records and PASSIVE_SIDE == "LEFT":
                preferred = (
                    vss_x - exterior_offset
                    - signal_pin_count * ROUTING_PITCH
                )
                direction = -1
            else:
                preferred = (
                    vdd_x + exterior_offset
                    + signal_pin_count * ROUTING_PITCH
                )
                direction = +1
            signal_pin_count += 1
            pin_x = unique_track_x(
                preferred,
                used_vertical_tracks,
                direction
            )
            net_tracks.append(pin_x)

        if not net_tracks:
            continue

        geometry.horizontal(
            geometry.m2,
            track_y,
            min(net_tracks),
            max(net_tracks),
            SIGNAL_WIDTH
        )

        if net in pin_set:
            pin_y = top_boundary if side == "TOP" else bottom_boundary
            geometry.add_via2(pin_x, track_y)
            geometry.vertical(geometry.m3, pin_x, track_y, pin_y)
            geometry.pad(geometry.m3, pin_x, pin_y, SIGNAL_WIDTH)
            geometry.add_m3_label(net, pin_x, pin_y)

    # 电源端口标签
    for pin in circuit["pins"]:
        if is_vdd_net(pin):
            geometry.add_m3_label(pin, vdd_x, top_boundary)
        elif is_vss_net(pin):
            geometry.add_m3_label(pin, vss_x, top_boundary)

    geometry.active_net = None
    lower_bound_by_net = {}
    for net, net_accesses in accesses.items():
        points = [
            (geometry.um(item["point"].x), geometry.um(item["point"].y))
            for item in net_accesses
        ]
        if len(points) >= 2:
            lower_bound_by_net[net] = (
                max(point[0] for point in points) - min(point[0] for point in points)
                + max(point[1] for point in points) - min(point[1] for point in points)
            )
    routed_nets = [net for net in geometry.route_length_by_net if net != "__POWER_RAILS__"]
    route_length_um = sum(geometry.route_length_by_net[net] for net in routed_nets)
    routing_lower_bound_um = sum(lower_bound_by_net.get(net, 0.0) for net in routed_nets)
    detour_ratio = (
        route_length_um / routing_lower_bound_um
        if routing_lower_bound_um > 1.0e-9 else 1.0
    )
    bend_count = sum(
        max(0, geometry.segment_count_by_net[net] - 1) for net in routed_nets
    )
    branch_count = sum(
        max(0, geometry.segment_count_by_net[net] - len(accesses.get(net, [])))
        for net in routed_nets
    )

    return {
        "left": vdd_x - 0.5 * POWER_RAIL_WIDTH - OUTER_MARGIN,
        "right": vss_x + 0.5 * POWER_RAIL_WIDTH + OUTER_MARGIN,
        "top": top_boundary + OUTER_MARGIN,
        "bottom": bottom_boundary - OUTER_MARGIN,
        "signal_nets": len(signal_nets),
        "via1_cut_count": geometry.via1_cut_count,
        "terminal_strap_count": geometry.terminal_strap_count,
        "source_drain_m3_stack_count": geometry.source_drain_m3_stack_count,
        "terminal_via2_cut_count": geometry.terminal_via2_cut_count,
        "terminal_strap_area_um2": (
            geometry.terminal_strap_area_dbu2 * layout.dbu * layout.dbu
        ),
        "degraded_single_via_terminals": geometry.degraded_single_via_terminals,
        "repair_affected_nets": sorted(REPAIR_AFFECTED_NETS),
        "routing_length_um": route_length_um,
        "routing_lower_bound_um": routing_lower_bound_um,
        "detour_ratio": max(1.0, detour_ratio),
        "via2_count": geometry.via2_count,
        "bend_count": bend_count,
        "branch_count": branch_count,
        "effective_passive_gap_um": EFFECTIVE_PASSIVE_GAP,
        "passive_pack_mode": PASSIVE_PACK_MODE_USED,
        "passive_obstruction_count": len(passive_records),
        "passive_route_intrusion_count": geometry.passive_route_intrusion_count,
        "passive_bypass_track_count": passive_bypass_track_count,
        "passive_cluster_bbox_um": passive_cluster,
        "mim_plus_gateway_count": sum(
            1 for record in passive_records
            if record["device"]["kind"] == "MIM"
        ),
    }


# ======================================================================
# 7. 主程序
# ======================================================================

def current_layout_context():
    if runtime_value("batch_mode"):
        layout = pya.Layout()
        layout.dbu = 0.001
        cell = layout.create_cell("TOP")
        return None, None, None, layout, cell, ""
    main_window = pya.Application.instance().main_window()
    view = main_window.current_view()
    if view is None:
        raise RuntimeError("当前没有打开Layout。")

    cell_view = view.active_cellview()
    if cell_view is None or not cell_view.is_valid():
        raise RuntimeError("当前没有有效的CellView。")

    filename = cell_view.filename()
    if not filename:
        raise RuntimeError(
            "当前Layout尚未保存。\n"
            "请先保存为GDS，再运行网表转换宏和自动布局宏。"
        )

    layout = cell_view.layout()
    cell = cell_view.cell
    if layout is None or cell is None:
        raise RuntimeError("无法取得当前Layout或Cell。")

    # 只允许在完全空白Cell中运行
    if not cell.is_empty():
        raise RuntimeError(
            "当前Cell不是空白Cell。\n\n"
            "为了避免覆盖已有版图，自动布局已经停止。\n"
            "请新建并保存一个空白Layout后重新运行。"
        )

    return main_window, view, cell_view, layout, cell, filename


def main():
    try:
        (
            main_window,
            view,
            cell_view,
            layout,
            top_cell,
            layout_filename,
        ) = current_layout_context()

        plan = {}
        plan_path = runtime_value("plan_json")
        if plan_path:
            with open(plan_path, "r", encoding="utf-8") as stream:
                plan = json.load(stream)
        global DEVICE_MIN_SPACE, PASSIVE_REGION_GAP, OUTER_MARGIN
        global PASSIVE_SIDE, CHANNEL_SCALE, PASSIVE_ORDER_POLICY
        global PASSIVE_ESCAPE_POLICY, PASSIVE_TRACK_OFFSET
        global REPAIR_AFFECTED_NETS, REPAIR_ATTEMPT
        global ADAPTIVE_PASSIVE_GAP, PASSIVE_PACK_MODE
        DEVICE_MIN_SPACE = float(plan.get("device_spacing_um", DEVICE_MIN_SPACE))
        PASSIVE_REGION_GAP = float(plan.get("passive_region_gap_um", PASSIVE_REGION_GAP))
        OUTER_MARGIN = float(plan.get("outer_margin_um", OUTER_MARGIN))
        PASSIVE_SIDE = "LEFT" if str(plan.get("passive_side", PASSIVE_SIDE)).upper() == "LEFT" else "RIGHT"
        CHANNEL_SCALE = min(1.40, max(0.75, float(plan.get("channel_scale", CHANNEL_SCALE))))
        PASSIVE_ORDER_POLICY = str(
            plan.get("passive_order_policy", PASSIVE_ORDER_POLICY)
        ).upper()
        PASSIVE_ESCAPE_POLICY = str(
            plan.get("passive_escape_policy", PASSIVE_ESCAPE_POLICY)
        ).upper()
        PASSIVE_TRACK_OFFSET = max(
            0.0, float(plan.get("passive_track_offset_um", PASSIVE_TRACK_OFFSET))
        )
        REPAIR_ATTEMPT = max(0, int(plan.get("repair_attempt", 0)))
        ADAPTIVE_PASSIVE_GAP = bool(plan.get("adaptive_passive_gap", True))
        PASSIVE_PACK_MODE = str(plan.get("passive_pack_mode", "AUTO")).upper()
        if PASSIVE_PACK_MODE not in ("AUTO", "ROW", "COLUMN"):
            PASSIVE_PACK_MODE = "AUTO"
        affected_nets = set()
        for short in plan.get("repair_short_nets", []):
            affected_nets.update(short.get("reference_nets", []))
        for opened in plan.get("repair_open_nets", []):
            if opened.get("reference_net"):
                affected_nets.add(opened["reference_net"])
        REPAIR_AFFECTED_NETS = affected_nets

        reference_path = runtime_value("source_netlist") or find_reference_netlist(layout_filename)
        circuit = parse_reference_netlist(reference_path)

        # 先根据非电源网络数量预留中央M2信号轨道
        all_nets = set()
        for device in circuit["devices"]:
            all_nets.update(device["nets"].values())
        signal_net_count = len([
            net for net in all_nets
            if not is_vdd_net(net) and not is_vss_net(net)
        ])
        channel_height = max(
            2.0,
            signal_net_count * ROUTING_PITCH
            + 2.0 * ROUTING_CHANNEL_MARGIN
        ) * CHANNEL_SCALE

        records = create_device_cells(layout, circuit)
        order = plan.get("device_order", [])
        order_index = {name: index for index, name in enumerate(order)}
        records.sort(key=lambda item: (
            order_index.get(item["device"]["name"], len(order)),
            item["device"]["name"],
        ))
        place_mos_rows(
            layout,
            top_cell,
            records,
            channel_height
        )
        place_passives(
            layout,
            top_cell,
            records,
            circuit,
            channel_height
        )
        placement_output = runtime_value("placement_gds")
        if placement_output:
            layout.write(placement_output)

        route_result = route_layout(
            layout,
            top_cell,
            circuit,
            records
        )

        output_path = runtime_value("output_gds")
        if output_path:
            layout.write(output_path)
        result_path = runtime_value("result_json")
        if result_path:
            bbox = top_cell.bbox()
            area_um2 = bbox.width() * bbox.height() * layout.dbu * layout.dbu
            footprint_area_um2 = sum(
                record["footprint_bbox"].area() * layout.dbu * layout.dbu
                for record in records if record.get("footprint_bbox") is not None
            )
            payload = {
                "status": "PASS",
                "top_cell": top_cell.name,
                "device_count": len(records),
                "signal_nets": route_result["signal_nets"],
                "bbox_um": [bbox.left * layout.dbu, bbox.bottom * layout.dbu,
                            bbox.right * layout.dbu, bbox.top * layout.dbu],
                "area_um2": area_um2,
                "footprint_area_um2": footprint_area_um2,
                "utilization_ratio": (
                    footprint_area_um2 / area_um2 if area_um2 > 0 else 0.0
                ),
                "plan": plan,
                "wide_terminal_via_arrays": (
                    route_result["degraded_single_via_terminals"] == 0
                ),
                "via1_cut_count": route_result["via1_cut_count"],
                "terminal_strap_count": route_result["terminal_strap_count"],
                "source_drain_m3_stack_count": route_result["source_drain_m3_stack_count"],
                "terminal_via2_cut_count": route_result["terminal_via2_cut_count"],
                "terminal_strap_area_um2": route_result["terminal_strap_area_um2"],
                "degraded_single_via_terminals": route_result["degraded_single_via_terminals"],
                "repair_affected_nets": route_result["repair_affected_nets"],
                "routing_length_um": route_result["routing_length_um"],
                "routing_lower_bound_um": route_result["routing_lower_bound_um"],
                "detour_ratio": route_result["detour_ratio"],
                "via2_count": route_result["via2_count"],
                "bend_count": route_result["bend_count"],
                "branch_count": route_result["branch_count"],
                "effective_passive_gap_um": route_result["effective_passive_gap_um"],
                "passive_pack_mode": route_result["passive_pack_mode"],
                "passive_obstruction_count": route_result["passive_obstruction_count"],
                "passive_route_intrusion_count": route_result["passive_route_intrusion_count"],
                "passive_bypass_track_count": route_result["passive_bypass_track_count"],
                "passive_cluster_bbox_um": route_result["passive_cluster_bbox_um"],
                "mim_plus_gateway_count": route_result["mim_plus_gateway_count"],
                "aspect_ratio": max(
                    bbox.width() / float(max(1, bbox.height())),
                    bbox.height() / float(max(1, bbox.width())),
                ),
            }
            with open(result_path, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)

        if runtime_value("batch_mode"):
            return

        view.add_missing_layers()
        view.zoom_fit()

        counts = defaultdict(int)
        for record in records:
            counts[record["device"]["kind"]] += 1

        show_info(
            "CNPDK自动布局布线最终版生成完成。\n\n"
            "参考网表：{}\n"
            "顶层电路：{}\n"
            "NMOS：{}\n"
            "PMOS：{}\n"
            "电阻：{}\n"
            "MIM电容：{}\n"
            "普通信号网络：{}\n\n"
            "布线约定：VDD左侧、VSS右侧，普通端口位于上/下边界；\n"
            "M2横向、M3纵向；M3标签使用42/10；\n"
            "已启用电阻自动旋转、局部逃逸、MIM 1.20um M2避让，\n"
            "并将VDD/VSS宽电源轨纳入M3间距规划。\n\n"
            "生成结果尚未自动保存。\n"
            "请先检查版图，再按Ctrl+S保存；最终仍建议手动运行DRC/LVS。"
            .format(
                os.path.basename(reference_path),
                circuit["name"],
                counts["NMOS"],
                counts["PMOS"],
                counts["RES"],
                counts["MIM"],
                route_result["signal_nets"],
            )
        )

    except Exception as error:
        # Batch mode has no QApplication. Re-raise so the controller receives
        # the real PCell/netlist/geometry error instead of crashing in QMessageBox.
        if runtime_value("batch_mode"):
            raise
        show_error(str(error))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        result_path = runtime_value("result_json")
        if result_path:
            with open(result_path, "w", encoding="utf-8") as stream:
                json.dump({"status": "ERROR", "error": str(error)}, stream, ensure_ascii=False, indent=2)
        raise
