# CNPDK Project Notice / 项目声明

## 中文说明

### 1. 项目性质

CNPDK 是作者独立开发的个人 Mini-PDK 与 EDA 自动化工程原型，主要用于求职作品展示、工程流程研究和技术交流。项目覆盖 KLayout Technology、参数化器件（PCell）、DRC/LVS 规则、Virtuoso 原理图支持，以及 AI 辅助自动布局布线与互连 DRC 修复。

本项目不属于商业项目，不代表作者曾参与任何晶圆厂量产 PDK 的开发或交付。

### 2. 工艺资料与规则来源

项目参考公开可获取的 180 nm CMOS/GF180MCU 风格工艺资料与通用版图设计知识，对图层、器件结构和规则进行了面向教学及工程验证目的的简化、重组和独立实现。

仓库不包含任何晶圆厂保密资料、受限生产文件、官方 Golden Deck、工艺模型或硅后标定数据。CNPDK 不是任何晶圆厂的官方 PDK，也不应被解释为对公开参考工艺的完整复现。

### 3. 验证结果说明

仓库中展示的 DRC、LVS、自动布局布线和自动修复结果，均来自项目自带规则及固定回归用例，用于证明软件流程能够运行并具有可复现性。这些结果不代表对任意电路、任意版图或实际制造工艺的普遍性能保证。

项目未经过流片、硅后测试或 Foundry sign-off，不具备用于生产设计、流片签核或可靠性认证的条件。最终版图仍需要工程师审核，并使用目标工艺的官方验证工具和规则重新签核。

### 4. AI 功能边界

AI 模型仅用于生成受约束的 Floorplan 规划、修复建议或候选参数。本地确定性程序负责 PCell 实例化、GDS 几何生成与修改、候选评分以及 DRC/LVS 调用。AI 不直接充当 DRC/LVS 签核引擎，也不能修改验证规则或绕过电气一致性门禁。

仓库不包含 API Key、访问令牌或其他用户凭据。第三方模型服务的使用应遵守其各自的服务条款和隐私政策。

### 5. 当前工程边界

本项目不包含完整生产级 SPICE 模型、PEX、器件噪声与统计模型、天线规则、密度填充、ESD、Latch-up、EM/IR、可靠性签核和硅后相关性验证。因此，本项目应被视为 Mini-PDK/EDA workflow prototype，而不是生产级 Foundry PDK 或商业 EDA 工具。

### 6. 第三方名称

KLayout、Cadence Virtuoso、DeepSeek、GF180MCU 及其他第三方产品、项目或商标的权利归各自所有者。本仓库与上述机构或项目不存在官方隶属、认证、背书或商业合作关系；相关名称仅用于说明兼容环境、参考来源和技术流程。

### 7. 查看与使用

本仓库主要用于招聘评估、个人作品展示、学习和技术讨论。除非仓库另行提供 `LICENSE` 文件，否则本声明不构成软件许可，也不授予复制、修改、再发布或商业使用权。任何实际工程使用均由使用者自行承担风险。

---

## English Notice

### Project status

CNPDK is an independently developed personal Mini-PDK and EDA automation prototype created for portfolio presentation, workflow research, and technical discussion. It includes KLayout technology data, parameterized devices, simplified DRC/LVS decks, Virtuoso schematic support, AI-assisted layout generation, and interconnect DRC repair.

This is not a commercial project and does not claim experience in the development or delivery of a production foundry PDK.

### Public references and independence

The implementation is based on publicly available 180 nm CMOS/GF180MCU-style references and general IC layout knowledge. Layer definitions, device structures, and verification rules have been simplified, reorganized, and independently implemented for educational and engineering-prototype purposes.

The repository does not contain confidential foundry information, restricted production files, official golden decks, qualified process models, or silicon-calibrated data. CNPDK is not an official PDK of any foundry and is not intended to be a complete reproduction of a referenced process.

### Verification scope

Displayed DRC, LVS, placement, routing, and repair results are produced with the packaged rules and fixed regression cases. They demonstrate workflow execution and reproducibility only; they do not guarantee performance for arbitrary circuits, layouts, or manufacturing processes.

The project has not been fabricated, silicon-validated, or foundry-qualified. It must not be used for production tape-out, sign-off, or reliability certification. Any real design requires engineering review and independent verification with the official rules and tools of the target process.

### AI scope

AI models are limited to constrained floorplan planning, repair proposals, or candidate parameters. Deterministic local software performs PCell instantiation, GDS generation and modification, candidate scoring, and DRC/LVS execution. AI output is not treated as sign-off evidence and cannot modify the rule decks or bypass connectivity checks.

No API keys, access tokens, or user credentials are included in this repository. Use of third-party model services remains subject to their respective terms and privacy policies.

### Third-party names and licensing

KLayout, Cadence Virtuoso, DeepSeek, GF180MCU, and other third-party names or trademarks belong to their respective owners. Their names are used only to identify compatible environments, public references, and workflow context. No affiliation, certification, endorsement, or commercial relationship is implied.

This repository is primarily intended for recruitment evaluation, portfolio review, learning, and technical discussion. Unless a separate `LICENSE` file is provided, this notice does not grant permission to copy, modify, redistribute, or commercially use the project. Use in any engineering activity is at the user's own risk.
