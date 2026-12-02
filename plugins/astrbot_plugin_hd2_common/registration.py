"""Use AstrBot registration only for independently installed entrypoints."""
import sys

from astrbot.api.star import Star


class SuiteComponent:
    """Business implementation called by the one Star registered by the suite."""

    def __init__(self, context):
        self.context = context


def _identity(value):
    return value


def plugin_bindings(package):
    """Return a base class and decorator selector for this installation layout."""
    parent = sys.modules.get(package.rpartition(".")[0])
    if getattr(parent, "HD2_SUITE_COMPONENTS", False):
        return SuiteComponent, lambda decorator: _identity
    return Star, _identity
