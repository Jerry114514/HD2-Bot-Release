"""Manage the short import names shared with the separately installed plugins."""
from importlib import invalidate_caches
from pathlib import Path
import sys


def release_local_modules(root):
    """Release only modules loaded from this suite's directory on a hot update.

    AstrBot owns the qualified marketplace package (including the component
    entrypoints). The shared libraries also support short names for the split
    deployment and CLI. Those aliases lie outside the framework's reload scope.
    """
    plugins = root / "plugins"
    aliases = {}
    for name, module in tuple(sys.modules.items()):
        top = name.partition(".")[0]
        if top == "hd2_config" and name == top:
            path = getattr(module, "__file__", None)
            if path and Path(path).resolve() == root / "hd2_config.py":
                aliases[name] = module
        elif top.startswith("astrbot_plugin_hd2_"):
            path = getattr(module, "__file__", None)
            locations = [path] if path else list(getattr(module, "__path__", ()))
            if locations and all(Path(p).resolve().is_relative_to(plugins / top) for p in locations):
                aliases[name] = module

    # The 1.0.20 market entrypoint imported registered child Stars by short
    # name. A live upgrade can encounter their orphan hooks and unbound tool.
    # Fresh installations and subsequent reloads have no such entrypoints.
    legacy_entries = {name for name in aliases if name.endswith(".main")}
    if legacy_entries:
        from astrbot.core.provider.register import llm_tools
        from astrbot.core.star.star import star_map, star_registry
        from astrbot.core.star.star_handler import star_handlers_registry

        for name in legacy_entries:
            metadata = star_map.get(name)
            if not metadata or metadata.root_dir_name is not None:
                continue
            for handler in star_handlers_registry.get_handlers_by_module_name(name):
                star_handlers_registry.remove(handler)
            for tool in list(llm_tools.func_list):
                if getattr(getattr(tool, "handler", None), "__module__", None) == name:
                    llm_tools.remove_func(tool.name)
            star_map.pop(name, None)
            if metadata in star_registry:
                star_registry.remove(metadata)
    for name in aliases:
        sys.modules.pop(name, None)
    invalidate_caches()
