"""命令行备份：写入 KB_DATA_DIR/backups/YYYYMMDD-HHMM/。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import backup  # noqa: E402


if __name__ == "__main__":
    destination = backup.create_backup()
    print(f"备份完成：{destination}")
    print(f"当前保留 {len(backup.list_backups())} 份备份（默认保留最近 14 份）")
