"""配置读取：全部运行参数来自环境变量或 .env，代码中不写死路径与地址。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """读取 .env，不覆盖已存在的环境变量。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def _int(name: str, default) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return int(default)


KB_HOST = os.environ.get("KB_HOST", "0.0.0.0")
KB_PORT = _int("KB_PORT", 8000)
KB_DATA_DIR = Path(os.environ.get("KB_DATA_DIR", str(BASE_DIR / "data"))).expanduser()

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
GEN_API_BASE = os.environ.get("GEN_API_BASE", OLLAMA_URL)
GEN_MODEL = os.environ.get("GEN_MODEL", "qwen3:8b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3")
EMBED_DIM = _int("EMBED_DIM", 1024)

SESSION_COOKIE = "kb_session"
CSRF_COOKIE = "kb_csrf"
SESSION_ABS_HOURS = 12
SESSION_IDLE_HOURS = 2

ALLOWED_EXT = {"pdf", "docx", "doc", "xls", "xlsx", "png", "jpg", "jpeg"}
PARSED_EXT = {"pdf", "docx"}

DEFAULT_SETTINGS = {
    "embed_model": EMBED_MODEL,
    "embed_dim": str(EMBED_DIM),
    "max_upload_mb": "600",
    "chunk_min_chars": "400",
    "chunk_max_chars": "700",
    "evidence_keywords": (
        "资格,资质,证照,证书,营业执照,财务报告,审计报告,报价表,开标一览表,法定代表,身份证明,社保"
    ),
    "gen_model": GEN_MODEL,
    "gen_api_base": GEN_API_BASE,
    "gen_timeout_sec": "300",
    "default_margin": "0.35",
    "req_extract_confidence": "0.6",
    "component_type_dict": "流程,方法论,承诺,案例,清单",
    "company_name": "中税标准税务师事务所有限公司",
    "company_aliases": "中税标准",
}

# 评分卡六个固定维度（与台账模板「评分卡」工作表一致）
DEFAULT_SCORECARD_ITEMS = [
    ("资质与强制要求满足度", 0.2, "全部强制项是否满足，评分项可拿到多少"),
    ("类似项目业绩匹配度", 0.2, "业绩数量、规模、行业与地区的接近程度"),
    ("人员资历与可用性", 0.2, "拟投入人员的资格、经验、是否被其他项目占用"),
    ("服务方案匹配度与差异化", 0.2, "方案组件覆盖度、针对性、可展示的差异化内容"),
    ("客户关系与竞争态势", 0.1, "与客户的合作历史、潜在对手数量与强度"),
    ("报价竞争力", 0.1, "历史可比价格与评分公式下的价格分预期"),
]

PROCUREMENT_METHODS = [
    "公开招标", "邀请招标", "竞争性磋商", "竞争性谈判", "询比", "询价", "比选", "单一来源", "其他",
]
RESULT_LABELS = {"win": "中标", "lose": "未中标", "void": "废标", "pending": "待定", "abandon": "放弃"}
RESULT_VALUES = {"中标": "win", "未中标": "lose", "废标": "void", "待定": "pending", "放弃": "abandon"}
DOC_TYPES = {
    "tender": "招标文件", "bid": "投标文件", "contract": "合同", "certificate": "证书", "other": "其他",
}
ELIGIBILITY_LABELS = {
    "pass": "通过", "fail": "不满足", "clarify": "待澄清",
    "alternative": "可替代", "consortium": "可联合体", "": "未判断",
}
REQUIREMENT_STATUS_LABELS = {
    "pending": "待确认",
    "satisfied": "已满足",
    "clarify": "待澄清",
    "alternative": "可替代",
    "consortium": "可联合体",
    "unmet": "不满足",
}
REQUIREMENT_TYPE_LABELS = {
    "qualification": "资格",
    "scoring": "评分",
    "deliverable": "交付",
    "other": "其他",
}
COMPONENT_STATUS_LABELS = {
    "pending": "待审核",
    "approved": "已通过",
    "rejected": "已退回",
    "retired": "已淘汰",
}
LINK_TYPE_LABELS = {
    "tender": "招标文件",
    "bid": "投标文件",
    "clarification": "澄清文件",
    "contract": "合同/验收",
    "other": "其他",
}
SCORECARD_DIMENSIONS = [item[0] for item in DEFAULT_SCORECARD_ITEMS]
STATUS_LABELS = {
    "uploaded": "待处理", "queued": "排队中", "parsing": "解析中", "chunking": "切分中",
    "embedding": "向量化中", "indexed": "已索引", "needs_ocr": "待识别", "failed": "失败",
}
ROLE_LABELS = {"admin": "管理员", "bidder": "投标专员", "viewer": "只读"}


def data_dir() -> Path:
    return KB_DATA_DIR


def db_path() -> Path:
    return KB_DATA_DIR / "kb.db"


def files_dir() -> Path:
    return KB_DATA_DIR / "files"


def images_dir() -> Path:
    return KB_DATA_DIR / "images"


def backups_dir() -> Path:
    return KB_DATA_DIR / "backups"


def tmp_dir() -> Path:
    return KB_DATA_DIR / "tmp"


def logs_dir() -> Path:
    return KB_DATA_DIR / "logs"


def seed_dir() -> Path:
    return KB_DATA_DIR / "seed"


def ensure_dirs() -> None:
    for path in (data_dir(), files_dir(), images_dir(), backups_dir(), tmp_dir(), logs_dir(), seed_dir()):
        path.mkdir(parents=True, exist_ok=True)
