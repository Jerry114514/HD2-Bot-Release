# HD2-Bot-Release 的授权范围

| 内容 | 适用规则 |
| --- | --- |
| [清单](REUSE.toml)中的 20 个代码及工作流文件的原创实现和本说明的原创文字 | © HD2-Bot contributors · [MITNC-1.1](LICENSES/LicenseRef-MITNC-1.1.txt)，仅在项目有权许可的范围内适用。 |
| [根 MIT 许可](LICENSE) 覆盖且未列入清单的项目代码 | 继续 MIT，保留 HD2-Bot contributors 及其他作者声明。 |
| 插件入口、适配层和 [AstrBot](https://github.com/AstrBotDevs/AstrBot/blob/master/LICENSE) | 入口调用框架 API。框架按 AGPL-3.0 适用条款处理，不附加 MITNC。组合分发前核对整体许可、对应源代码及修改版网络交互义务。 |
| 配装模块及随附数据 | 依 [上游记录](plugins/astrbot_plugin_hd2_roll/runtime/UPSTREAM.md) 核对来源版本，保留各部分原许可。 |
| 战报、表格、[Wiki](https://helldivers.wiki.gg/) 材料、社区译文和渲染图片 | 保留来源、作者、修改记录及适用的 CC BY-NC-SA 等原条款。图片中的游戏素材单独核对。 |
| Pillow、Beautiful Soup、RapidFuzz、Playwright 和 websocket-client | 各依赖及其随附组件按上游许可处理。 |

游戏数值、名称、官方译名、文本、美术和音频等涉及 Arrowhead Game Studios、Sony Interactive Entertainment 或相应权利人的内容，项目不代为授权。对事实本身不主张排他版权。第三方代码、资产、依赖和社区译文保留原有权利及适用条款。

同一文件没有新增 MIT 与 MITNC 二选一的许可。已发布版本的许可继续有效。本次变更自包含该清单的版本起适用，旧版本已授予的 MIT 权利不受影响。清单以外的文件仍按原条款处理。即使在所列路径内，外部组件、示例中的原始材料及第三方文字也不纳入 MITNC。

## 如何核对

[文件标注](REUSE.toml)只列出本次明确适用的路径。MITNC-1.1 是源码可见许可，不是 OSI 开源许可。第 2(d) 节的独立用户例外完整保留，以[上游全文](https://github.com/the-shop/mitnc/blob/ae1b101db4b537710ae8634c95a265a903932d22/LICENSE)为准。随附原文中的 The Shop 署名来自许可模板。
