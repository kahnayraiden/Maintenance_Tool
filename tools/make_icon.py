"""Write the application icon (drawn by gui/style.py) to an .ico file for the executable."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from maintenance_tool.gui.style import draw_icon  # noqa: E402


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "assets" / "app.ico")
    target.parent.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication([])
    ok = draw_icon(256).toImage().save(str(target), "ICO")
    del app
    print(f"{'written' if ok else 'FAILED'}: {target}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
