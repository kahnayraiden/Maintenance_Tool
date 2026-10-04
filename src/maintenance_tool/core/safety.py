"""Read-only safety guard.

The tool only reads pages and downloads backups. Every click goes through :func:`check_click`:
buttons whose label contains a protected word (Apply, Save, Reboot, Delete, …) are refused unless the
calling step explicitly allows that exact label (e.g. the backup page's "Apply" after the form has been
verified to be in *backup* mode). Menu navigation has its own, narrower deny list.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from maintenance_tool.core.errors import UnsafeActionBlocked
from maintenance_tool.core.locate import matches_text

PROTECTED_ACTION_WORDS = re.compile(
    r"\b(apply|save|reboot|restart|reload|reset|delete|remove|restore|upgrade|update|upload|install|"
    r"factory|format|shut ?down|power ?off|erase|clear|copy|activate|import|commit|write|default|"
    r"duplicate|rollback|revert|disable|enable|add|edit|change|set)\b",
    re.I,
)
PROTECTED_NAV_WORDS = re.compile(r"\b(reboot|restart|reset|factory|erase|format|shut ?down|power ?off)\b", re.I)


def check_click(label: str, allow: Iterable[str] = (), purpose: str = "") -> None:
    """Raise UnsafeActionBlocked when ``label`` looks like a configuration-changing action."""
    hit = PROTECTED_ACTION_WORDS.search(label or "")
    if hit and not any(matches_text(pattern, label) for pattern in allow):
        raise UnsafeActionBlocked(
            f"refused to click '{label}' ({purpose or 'action'}): protected word '{hit.group(0)}'"
        )


def check_navigation(label: str, purpose: str = "") -> None:
    hit = PROTECTED_NAV_WORDS.search(label or "")
    if hit:
        raise UnsafeActionBlocked(f"refused to open menu '{label}' ({purpose or 'navigation'}): protected word '{hit.group(0)}'")
