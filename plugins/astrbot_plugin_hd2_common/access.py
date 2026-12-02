"""HD2 event scope shared by split plugins and the marketplace suite."""
from . import data


PLATFORMS = {
    "aiocqhttp": "napcat",
    "qq_official": "qq_official",
    "qq_official_webhook": "qq_official",
}


def excluded_target(adapter, group_id, platform_name, setting=None):
    """Apply current configuration to an event or a saved notification target."""
    setting = setting or data.setting
    selected = setting("bot", "platform_id", default="")
    if selected and adapter != selected:
        return "adapter"
    groups = setting("bot", "groups", default=[]) or []
    if not groups or group_id is None:
        return None
    platform = PLATFORMS.get(platform_name)
    configured = setting("bot", "platform", default="napcat")
    if configured in ("snowluma", "onebot"):
        configured = "napcat"
    if platform is not None and platform != configured:
        return None  # Other adapters can use a different group ID namespace.
    if group_id not in {str(group) for group in groups}:
        return "group"
    return None


def excluded_scope(event, setting=None):
    adapter = str(getattr(event, "unified_msg_origin", "")).partition(":")[0]
    group = str(getattr(getattr(event, "message_obj", None), "group_id", "") or "")
    private = getattr(event, "is_private_chat", lambda: not group)()
    platform_name = getattr(event, "get_platform_name", lambda: None)()
    return excluded_target(adapter, None if private else group, platform_name, setting)


def event_allowed(event):
    # The guard makes one decision for the full event. A user may also install
    # a command or a button handler without the guard.
    if hasattr(event, "_hd2_in_scope"):
        return event._hd2_in_scope
    return excluded_scope(event) is None
