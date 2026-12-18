"""命令行恢复：make restore BACKUP=备份目录（须先停止服务）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import backup, config  # noqa: E402


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法：python scripts/restore.py <备份目录>")
        raise SystemExit(2)
    source = Path(sys.argv[1])
    print(f"数据目录：{config.data_dir()}")
    backup.restore_backup(source)
    print(f"已从 {source} 恢复数据库与文件目录。请重新启动服务后检查首页统计与登录。")
