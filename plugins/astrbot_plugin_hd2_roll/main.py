"""Seven-slot result-only draw for every presentation path."""
import os
import sys
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from astrbot.api import logger
from astrbot.api.event import filter
from astrbot_plugin_hd2_common.registration import plugin_bindings
from astrbot_plugin_hd2_common.commands import parse_event
from astrbot_plugin_hd2_common import errors
from astrbot_plugin_hd2_common.runtime import blocking, text_reply, request_scope
from astrbot_plugin_hd2_common.delivery import prepare
from astrbot_plugin_hd2_common.diagnostics import hd2_log
from astrbot_plugin_hd2_roll.loadout import draw,format_result


def render(result):
    from astrbot_plugin_hd2_roll.roll_card import render_roll_card
    return render_roll_card(result=result)


PluginBase, register_handler = plugin_bindings(__package__)


class Hd2RollPlugin(PluginBase):
    @register_handler(filter.event_message_type(filter.EventMessageType.ALL))
    @request_scope
    async def keyword_trigger(self,event):
        parsed=parse_event(event)
        if not parsed or parsed[0]!="roll":
            return
        _,args,plain=parsed
        if args not in ("","纯随机","random","pure"):
            yield text_reply(event, "⚠️ 随机战备不接受该参数。\n💡 用法：/roll 或 /roll 纯随机；加 t / 文字查看纯文本。")
            event.stop_event()
            return
        try:
            result=await blocking(draw,"pure" if args else "assessment")
            text=format_result(result)
            items,mode=await prepare(event,plugin="roll",view=result,text=text,plain=plain,
                                     render_fn=render)
            for item in items:
                yield item
            hd2_log("generated",plugin="roll",group=getattr(event.message_obj,"group_id",""),
                    user=event.get_sender_id(),platform=getattr(event,"unified_msg_origin",""),
                    output_mode=mode)
        except Exception as error:
            hd2_log("failed",plugin="roll",detail=type(error).__name__)
            yield text_reply(event, errors.friendly("roll", error))
        finally:
            event.stop_event()
