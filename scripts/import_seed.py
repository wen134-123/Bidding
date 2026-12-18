"""命令行导入种子台账：python scripts/import_seed.py [文件路径]"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, db, importer  # noqa: E402


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else config.seed_dir() / "投标决策台账模板.xlsx"
    conn = db.connect()
    db.init_db(conn)
    parsed = importer.parse_workbook(str(path))
    plan = importer.plan_import(conn, parsed, "upsert")
    outcome = importer.apply_import(conn, plan, None)
    conn.close()
    print(f"文件：{path}")
    print(f"新增 {outcome['counts']['inserted']} · 更新 {outcome['counts']['updated']} · "
          f"跳过 {outcome['counts']['skipped']} · 失败 {outcome['counts']['failed']}")
    for item in plan.errors:
        print(f"  行 {item['row']}：{item['reason']}")
