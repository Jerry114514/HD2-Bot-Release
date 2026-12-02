"""Real QQ keyboard encode → callback decode → Wiki handler → QQ API payload, with HTTP replaced."""
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


async def check_wiki_buttons(modules, scheduler, Event, sandbox):
    from astrbot.api.event import MessageChain, filter
    if not hasattr(filter, "button_action"):
        return 0
    from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import QQOfficialMessageEvent
    from astrbot.core.platform.sources.qqofficial.qqofficial_platform_adapter import QQOfficialPlatformAdapter
    from astrbot_plugin_hd2_common.choices import choices
    from botpy.api import BotAPI
    from botpy.interaction import Interaction

    wiki = modules["wiki"]
    entry = {"status": "resolved", "title": "词条一", "text": "所选词条的完整正文。", "rev": "7",
             "url": "https://example.invalid/wiki/page", "tables": [], "candidates": [], "search_complete": True}
    menu = {**entry, "status": "ambiguous", "title": "机甲",
            "candidates": [{"title": "词条一", "pageid": 7}, {"title": "词条二", "pageid": 8}]}

    def lookup(keyword, include_tables=True, deadline=None, selected=None):
        if selected is None:
            return menu
        assert selected["pageid"] == 7
        return entry

    cases = 0
    png = (sandbox / "fixture.png").read_bytes()
    with patch.object(wiki, "wiki_lookup", side_effect=lookup), \
         patch.object(wiki, "render", return_value=png):
        for platform, scene, fail in (("qq_official", "group", False), ("qq_official_webhook", "c2c", False),
                                      ("qq_official", "group", True)):
            choices.clear()
            request = Event("/wiki 机甲", platform, True, private=scene == "c2c")
            request.session.session_id = "fixture-group" if scene == "group" else "fixture-user"
            await scheduler.execute(request)
            keyboard = QQOfficialMessageEvent._parse_keyboard(MessageChain(chain=request.sent[0]))
            button = keyboard["content"]["rows"][0]["buttons"][0]
            assert button["action"]["type"] == 1
            assert keyboard["content"]["rows"][-1]["buttons"][-1]["render_data"]["label"] == "取消"
            calls = []

            async def http(route, json):
                calls.append((route.path, dict(json)))
                if route.path.endswith("/files"):
                    assert json["file_type"] == 1 and not json["srv_send_msg"]
                    assert base64.b64decode(json["file_data"], validate=True) == png
                    return {"file_info": "fixture-file", "file_uuid": "fixture-uuid", "ttl": 30}
                if fail and json.get("msg_type") == 7:
                    raise RuntimeError("fixture media rejection")
                return {"id": "fixture-reply"}

            api = BotAPI(SimpleNamespace(request=AsyncMock(side_effect=http)))
            raw = Interaction(api, "outer-event", {
                "id": "inner-interaction", "scene": scene, "application_id": "fixture-bot",
                "group_openid": "fixture-group", "user_openid": "fixture-user", "group_member_openid": "fixture-user",
                "data": {"resolved": {"button_id": button["id"], "button_data": button["action"]["data"]}},
            })
            incoming = QQOfficialPlatformAdapter._parse_interaction_from_qqofficial(raw)
            event = QQOfficialMessageEvent("", incoming, request.platform_meta,
                                           request.session.session_id, SimpleNamespace(api=api))
            await scheduler.execute(event)
            routes = [route.rsplit("/", 1)[-1] for route, _ in calls]
            assert routes == (["files", "messages", "messages"] if fail else ["files", "messages"]), (routes, calls)
            media = calls[1][1]
            assert media["media"]["file_info"] == "fixture-file" and media["event_id"] == "outer-event"
            assert media["msg_type"] == 7 and not media.get("msg_id")
            target = "fixture-group" if scene == "group" else "fixture-user"
            assert media.get("group_openid", media.get("openid")) == target
            if fail:
                fallback = calls[-1][1]
                assert fallback["event_id"] == "outer-event" and fallback["msg_type"] == 0
                assert entry["text"] in fallback["content"] and entry["url"] in fallback["content"]
            assert event.is_stopped() and not choices.menus
            cases += 1
    return cases
