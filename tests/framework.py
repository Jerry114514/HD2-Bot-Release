"""Small event contract doubles; no QQ transport or production framework state."""
import base64
import sys
import types


class _NullLogger:
    """Stand-in for ``astrbot.api.logger``; deliberately not Python ``logging``."""

    @staticmethod
    def _emit(message, *args, **kwargs):
        return None

    debug = info = warning = error = _emit


def install():
    def decorator(*args, **kwargs):
        def bind(fn):
            fn.priority = kwargs.get("priority", 0)
            return fn
        return bind
    def tool_decorator(*args, **kwargs):
        def bind(fn):
            fn.tool_name = kwargs.get("name") or fn.__name__
            return fn
        return bind
    class Star:
        def __init__(self, context=None):
            self.context = context
    class Component:
        def __init__(self, *args, **kwargs):
            self.__dict__.update(kwargs)
    class Image(Component):
        @classmethod
        def fromBytes(cls, data):
            return cls(file="base64://" + base64.b64encode(data).decode("ascii"))
    class TextPart:
        """Stand-in for ``astrbot.core.agent.message.TextPart``."""

        def __init__(self, text="", *args, **kwargs):
            self.text = text
            self._no_save = False

        def mark_as_temp(self):
            self._no_save = True
            return self

        def model_dump_for_context(self):
            data = {"type": "text", "text": self.text}
            if self._no_save:
                data["_no_save"] = True
            return data
    modules = {name:types.ModuleType(name) for name in ["astrbot", "astrbot.api", "astrbot.api.event", "astrbot.api.star", "astrbot.api.message_components", "astrbot.core", "astrbot.core.agent", "astrbot.core.agent.message", "astrbot.core.message", "astrbot.core.message.components"]}
    modules["astrbot.api"].logger = _NullLogger()
    modules["astrbot.core.agent.message"].TextPart = TextPart
    modules["astrbot.api.event"].AstrMessageEvent = Event
    modules["astrbot.api.event"].filter = types.SimpleNamespace(
        event_message_type=decorator, on_llm_request=decorator,
        on_llm_response=decorator,
        button_action=decorator,
        llm_tool=tool_decorator,
        EventMessageType=types.SimpleNamespace(ALL=0,GROUP_MESSAGE=1),
    )
    modules["astrbot.api.star"].Star = Star
    modules["astrbot.api.star"].Context = object
    modules["astrbot.api.star"].register = decorator
    for name in ("astrbot.api.message_components", "astrbot.core.message.components"):
        for cls in ("At", "Plain", "Reply", "ActionRow", "ButtonInteraction"):
            setattr(modules[name], cls, type(cls, (Component,), {}))
        modules[name].Image = Image
        class _CallbackAction(Component):
            pass
        class _Button(Component):
            Style = types.SimpleNamespace(DEFAULT="default", PRIMARY="primary", SUCCESS="success", DANGER="danger")
            CallbackAction = _CallbackAction
        setattr(modules[name], "Button", _Button)
    sys.modules.update(modules)
    class MessageChain:
        def __init__(self, chain=None):
            self.chain = list(chain or [])
        def message(self, text):
            self.chain.append(("message", text))
            return self
        def file_image(self, path):
            self.chain.append(("image", path))
            return self
    modules["astrbot.api.event"].MessageChain = MessageChain


class Result(tuple):
    def use_t2i(self, value):
        self.use_t2i_ = value
        return self
    def use_markdown(self, value):
        self.use_markdown_ = value
        return self


class Event:
    def __init__(self, text, group="official-group-A", user="official-user-B", wake=True):
        self.message_str=text
        self.message_obj=types.SimpleNamespace(group_id=group,raw_message={})
        self.unified_msg_origin="test_adapter:GroupMessage:"+group
        self.user=user
        self.wake=wake
        self.stopped=False
        self._extras={}
    def get_sender_id(self):return self.user
    def get_self_id(self):return "self"
    def get_platform_name(self):return "aiocqhttp"
    def is_wake_up(self):return self.wake
    def get_messages(self):return []
    def get_sender(self):return types.SimpleNamespace(card="",nickname="tester")
    def set_extra(self,key,value):self._extras[key]=value
    def get_extra(self,key=None,default=None):return self._extras if key is None else self._extras.get(key,default)
    def stop_event(self):self.stopped=True
    async def send(self, chain):
        self.sent = getattr(self, "sent", [])
        self.sent.append(chain)
    def plain_result(self,text):return Result(("text",text))
    def image_result(self,path):return ("image",path)
    def chain_result(self,components):return Result(("chain",components))
