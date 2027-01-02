# HD2-Bot-Release 的授权范围

| 内容 | 适用规则 |
| --- | --- |
| [清单](REUSE.toml)中的 62 个代码及工作流文件的原创实现和本说明的原创文字 | © HD2-Bot contributors · [MITNC-1.1](LICENSES/LicenseRef-MITNC-1.1.txt)，仅在项目有权许可的范围内适用。 |
| [根 MIT 许可](LICENSE) 覆盖且未列入清单的项目代码 | 继续 MIT，保留 HD2-Bot contributors 及其他作者声明。 |
| 本项目的 [套件入口](main.py)、子插件入口及框架适配代码 | 继续 MIT。包括事件与会话处理、命令分派、消息投递、插件注册、框架日志及数据目录适配。兼有适配和业务逻辑的文件未纳入新清单。 |
| [AstrBot](https://github.com/AstrBotDevs/AstrBot/blob/master/LICENSE) 及其代码 | 遵循上游 AGPL-3.0，不附加 MITNC 条件。分发组合程序前须另行核对整体许可、对应源代码及修改版网络交互义务。分文件声明不授予上游许可例外。 |
| 配装模块及随附数据 | 依 [上游记录](plugins/astrbot_plugin_hd2_roll/runtime/UPSTREAM.md) 核对来源版本，保留各部分原许可。 |
| 战报、表格、[Wiki](https://helldivers.wiki.gg/) 材料、社区译文和渲染图片 | 保留来源、作者、修改记录及适用的 CC BY-NC-SA 等原条款。图片中的游戏素材单独核对。 |
| Pillow、Beautiful Soup、RapidFuzz、Playwright 和 websocket-client | 各依赖及其随附组件按上游许可处理。 |

游戏数值、名称、官方译名、文本、美术和音频等涉及 Arrowhead Game Studios、Sony Interactive Entertainment 或相应权利人的内容，项目不代为授权。对事实本身不主张排他版权。第三方代码、资产、依赖和社区译文保留原有权利及适用条款。

同一文件没有新增 MIT 与 MITNC 二选一的许可。已发布版本的许可继续有效。各文件自首次列入清单的版本起适用 MITNC，旧版本已授予的 MIT 权利不受影响。清单以外的文件仍按原条款处理。即使在所列路径内，外部组件、示例中的原始材料及第三方文字也不纳入 MITNC。

## 业务代码与数据的边界

- [界面布局](plugins/astrbot_plugin_hd2_common/ui/layout.py)、[战报渲染](plugins/astrbot_plugin_hd2_war_report/report_card.py)、[名称匹配](plugins/astrbot_plugin_hd2_common/search.py)、[Wiki 表格解析](plugins/astrbot_plugin_hd2_wiki/tables.py)等按清单授权。渲染、查询或解析的内容不因经过这些程序而改变许可。
- [BTK 引擎](plugins/astrbot_plugin_hd2_btk/sdk/engine.js)的 MITNC 标注仅涵盖本项目的原创计算实现。保留文件中的 Wiki 规则来源说明，不就游戏规则、公式、数据或引用材料授予新许可。
- [译名表及来源](plugins/astrbot_plugin_hd2_common/sources.py)、[战况数据处理](plugins/astrbot_plugin_hd2_common/data.py)、[战术计算](plugins/astrbot_plugin_hd2_common/tactical.py)及[含结构数值的拆毁模块](plugins/astrbot_plugin_hd2_btk/sdk/demolition.js)保留原权利状态。
- [配装抽取逻辑](plugins/astrbot_plugin_hd2_roll/loadout.py)与同步取得的上游运行文件分别处理，清单不覆盖上游快照。

## 如何核对

[文件标注](REUSE.toml)只列出本次明确适用的路径。MITNC-1.1 是源码可见许可，不是 OSI 开源许可。第 2(d) 节的独立用户例外完整保留，以[上游全文](https://github.com/the-shop/mitnc/blob/ae1b101db4b537710ae8634c95a265a903932d22/LICENSE)为准。随附原文中的 The Shop 署名来自许可模板。
