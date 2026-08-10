# AIDRC_002_ALL_RULES

综合回归用例。输入版图在用户的 CNPDK 规则下 LVS PASS，并包含当前路由修复范围内的14类DRC，共44个KLayout Marker：

- M1/M2/M3 minimum width and minimum spacing
- Via1/Via2 minimum size and minimum spacing
- M1/M2 enclosure of Via1
- M2/M3 enclosure of normal Via2

`config.json` 默认指向本用例。`AIDRC_test_ALL_DRC.lyrdb` 和 `TOP_LVS.lvsdb` 是输入基线证据，不作为运行时验证结果；运行时始终重新调用配置中指定的正式DRC/LVS deck。
