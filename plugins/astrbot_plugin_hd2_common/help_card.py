"""Shared command list, text help and field manual card."""
import os

from astrbot_plugin_hd2_common.paths import plugin_cache_dir
from astrbot_plugin_hd2_common.ui.frame import (
    _hud_head,
)
from astrbot_plugin_hd2_common.ui.pages import render_cached
from astrbot_plugin_hd2_common.ui.tokens import (
    CYAN,
    DIM,
    GOLD,
    LINE2,
    MUTE,
    PAD,
    PANEL,
    TEXT,
    F,
    W,
)
from astrbot_plugin_hd2_common.ui.typography import measure

HELP_SECTIONS = [
    ("战况速报", "INTEL", [
        ("/战报", "银河战况速报卡：MO、战略指令、战略机遇、次要指令、目标星球与兵力分布"),
        ("/重要指令", "独立 MO 通知卡：官方中文全文、三类特别指令、任务状态与定位链接"),
        ("/战线", "全银河战线列表：各战区解放/防御进度与交战双方"),
        ("/dss", "民主空间站：全部战术行动同屏，大图、说明、状态与捐献进度"),
        ("/战役", "活动战役档案墙：头图、全部阶段简报/战报、结果与奖励"),
        ("/api", "每分钟监测主仓 Issue；当前会话在内容变化时自动接收，支持手动重播"),
    ]),
    ("星球情报", "PLANET INTEL", [
        ("/星球 星球名", "星球指挥台卡：解放环、区域战况、环境词条、战术目标与目标链接"
                       "（中英文均可；/星球 名 同效）"),
        ("/银河星图", "快捷指令直达线上中文星图（浏览器打开：星球战况与补给线）"),
    ]),
    ("配装与变种", "LOADOUT & VARIANTS", [
        ("/roll", "整套七槽配装：主手/副手/手雷 + 四战备，只显示结果与装备图标"),
        ("/变种名", "该变种当前出没星球（如 /孢裂变种）"),
    ]),
    ("伤害测试", "BALLISTICS", [
        ("/btk 武器 敌人 部位", "伤害 HUD 卡：BTK/TTK、打残/致死和卡阈值对比"
                          "（如 /btk AR-23 武斗虫 头部）"),
        ("BTK 可选参数", "接在主命令后：距离=米；角度=0–3 或 正面/小角度/大角度/极端；"
                         "破片=数量；波及=部位1,部位2。参数与主命令一起发送"),
        ("/btk 卡阈值 武器 [全部]", "阈值矩阵卡：默认只扫致死部位；加“全部”扫描所有部位"),
        ("/btk DOT-FIRE 敌人", "持续伤害卡：每跳伤害、触发次数、总时长与元素倍率（无需部位）"),
        ("/btk 武器 / 敌人", "查看武器 ID、敌人阵营和指定敌人的可用部位"),
        ("/拆毁值 来源", "直击/爆炸分行判定，并对照广播塔、虫穴、构筑者和设施"),
        ("/拆毁值 来源 目标", "指定目标的 DF、门槛、爆炸距离和最大拆毁距离"),
        ("/拆毁值 直击 / 爆炸物 / 常见目标 / 建筑", "查看直击来源、爆炸曲线、常见目标和完整目标门槛"),
    ]),
    ("AI 增强", "AUGMENT", [
        ("/分析", "AI 战局分析：威胁评估与目标建议（需配置 LLM，失败时明确提示）"),
    ]),
    ("资料库", "WIKI", [
        ("/wiki 关键词", "Helldivers 中文 Wiki 词条查询长图：数据表 + 正文摘要 + 主图"
                       "（如 /wiki 战略配备、/wiki 轨道120MM高爆弹火力网）"),
    ]),
]


HELP_NOTES = [
    "官方平台需 @机器人；协议端（SnowLuma/NapCat）可直接 /指令；名称支持中英文",
    "默认输出战术 HUD 图片卡，渲染失败自动回退文本；指令后加 t 可要纯文本",
    "新 MO 首次被战况命令发现时自动通知一次；/战报 和 /重要指令 始终显示当期内容",
    "没有官方独立 MINOR ORDER 时，次要指令只标记为“重要指令附加目标”",
    "名称无法确定时可先用 /wiki 查询标准写法，再执行 /btk 或 /拆毁值",
    "进群欢迎仅协议端通道（SnowLuma/NapCat）；战况以源数据时间与陈旧提示为准",
]


HELP_TAGLINE = "为超级地球而战！"


def build_help_text():
    """/帮助 纯文本版（与图片卡同源数据，保证两条输出永不脱节）"""
    lines = ["📖 绝地潜兵2 战报机器人 · 作战手册", ""]
    lines.append("直接发送指令即可（无需 @，以 / 开头），默认输出图片卡：")
    lines.append("")
    for cn, _en, rows in HELP_SECTIONS:
        lines.append(f"━━ {cn} ━━")
        for cmd, desc in rows:
            lines.append(f"▶ {cmd} —— {desc}")
        lines.append("")
    for note in HELP_NOTES:
        lines.append(f"· {note}")
    lines.append("")
    lines.append(HELP_TAGLINE)
    return "\n".join(lines)


def _draw_help(dr, img):
    y = _hud_head(dr, img, "群使用说明", "HELLDIVERS 2 · FIELD MANUAL")
    inner = W - 2 * PAD
    command_w = 285
    desc_x = PAD + command_w + 24
    y = measure(dr, "直接发送指令查看图片，末尾加 t 或“文字”可阅读纯文本。", F(19), inner).draw(dr, PAD, y, DIM) + 16
    for title, en, rows in HELP_SECTIONS:
        y += 12
        dr.text((PAD, y), title, font=F(25, True), fill=GOLD)
        dr.text((W - PAD, y + 6), en, font=F(13), fill=MUTE, anchor="ra")
        y += 44
        for index, (cmd, desc) in enumerate(rows):
            label = measure(dr, cmd, F(19, True), command_w - 24)
            body = measure(dr, desc, F(19), W - PAD - 14 - desc_x)
            h = max(label.height, body.height) + 20
            if index % 2 == 0:
                dr.rectangle((PAD, y, W - PAD, y + h), fill=PANEL)
            label.draw(dr, PAD + 12, y + 10, TEXT)
            body.draw(dr, desc_x, y + 10, DIM)
            y += h
        y += 8
    dr.line((PAD, y, W - PAD, y), fill=LINE2)
    y += 18
    for note in HELP_NOTES:
        dr.ellipse((PAD + 2, y + 11, PAD + 8, y + 17), fill=CYAN)
        y = measure(dr, note, F(17), inner - 24).draw(dr, PAD + 20, y, DIM) + 8
    return y + 8


def render_help_card(out_dir=None):
    """/帮助 图片卡：作战手册（零外部依赖，内容见 HELP_SECTIONS）。失败返回 None。"""
    out_dir = out_dir or CACHE_DIR
    try:
        os.makedirs(out_dir, exist_ok=True)
        return render_cached(
            os.path.join(out_dir, "help_card.png"),
            os.path.join(out_dir, "help_card.meta.json"),
            "help-v12", _draw_help, column_height=3800, static=True,
            caption="作战手册 · 指令全集 · 加 t 或 文字 可直接输出纯文本")
    except Exception:
        if os.environ.get("HD2_CARD_DEBUG"):
            import traceback
            traceback.print_exc()
        return None


CACHE_DIR = str(plugin_cache_dir("astrbot_plugin_hd2_lookup", create=False))
