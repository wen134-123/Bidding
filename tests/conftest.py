"""pytest 公共夹具：临时数据目录、应用客户端、假嵌入服务、测试文档。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA_DIR = tempfile.mkdtemp(prefix="kb-test-")
os.environ["KB_DATA_DIR"] = DATA_DIR
os.environ["KB_ADMIN_PASSWORD"] = "admin12345"
os.environ["KB_ADMIN_USERNAME"] = "admin"
os.environ["KB_DISABLE_WORKER"] = "1"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"
os.environ["EMBED_DIM"] = "1024"

from fastapi.testclient import TestClient  # noqa: E402

from app import config, db  # noqa: E402
from app.main import app  # noqa: E402

SEED_XLSX = ROOT / "data" / "seed" / "投标决策台账模板.xlsx"


def reset_database() -> None:
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(config.db_path()) + suffix)
        if path.exists():
            path.unlink()
    for directory in (config.files_dir(), config.tmp_dir()):
        shutil.rmtree(directory, ignore_errors=True)
    config.ensure_dirs()


@pytest.fixture()
def client():
    reset_database()
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, username: str = "admin", password: str = "admin12345") -> str:
    client.get("/login")
    csrf = client.cookies.get("kb_csrf")
    response = client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return client.get("/api/auth/me").json()["csrf_token"]


@pytest.fixture()
def admin(client):
    csrf = login(client)
    return client, csrf


def _vector_for(text: str, dim: int = 1024) -> list[float]:
    vector = [0.0] * dim
    for char in text:
        vector[ord(char) % dim] += 1.0
    norm = sum(value * value for value in vector) ** 0.5 or 1.0
    return [value / norm for value in vector]


class _FakeEmbedHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # /api/tags
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"models": []}).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        inputs = payload.get("input") or []
        body = json.dumps({"embeddings": [_vector_for(text) for text in inputs]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静默
        return


@pytest.fixture()
def fake_embed(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeEmbedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(config, "OLLAMA_URL", url)
    yield url
    server.shutdown()


def make_text_pdf(path: Path, pages: int = 6) -> Path:
    import fitz

    doc = fitz.open()
    body = (
        "我方充分理解本项目需求，将配置专职项目经理与驻场税务师团队，按周提交工作简报，"
        "按月组织质量复核，确保服务响应时间不超过两小时。针对驻场人员排班，采用主备轮换机制，"
        "保证节假日与申报期人员到位，并安排专人对接纳税人咨询与资料交接。"
    )
    for index in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((60, 50), f"第{index}章 服务方案", fontsize=20, fontname="china-s")
        page.insert_text((60, 90), f"{index}.1 项目理解", fontsize=15, fontname="china-s")
        paragraph = (
            f"要点说明：{body}"
            "每季度开展一次服务质量回访，形成书面记录归档备查，确保问题闭环处理。"
        )
        page.insert_textbox(
            fitz.Rect(60, 110, 520, 340), paragraph, fontsize=10.5, fontname="china-s"
        )
        page.insert_text((60, 370), f"{index}.2 人员配置", fontsize=15, fontname="china-s")
        page.insert_textbox(
            fitz.Rect(60, 390, 520, 520),
            "项目经理一名，注册税务师两名，均为全职投入，具备银行与烟草行业经验，"
            "并配备一名助理负责资料整理与进度跟踪。",
            fontsize=10.5,
            fontname="china-s",
        )
    doc.save(path)
    doc.close()
    return path


def make_scanned_pdf(path: Path) -> Path:
    import fitz

    doc = fitz.open()
    doc.new_page()
    doc.save(path)
    doc.close()
    return path


def make_text_docx(path: Path) -> Path:
    from docx import Document

    document = Document()
    document.add_heading("第一章 服务承诺", level=1)
    document.add_paragraph(
        "我方承诺在合同签订后三个工作日内完成团队组建，并在每个申报期前两周进驻现场，"
        "提供汇算清缴、税务风险检查与日常咨询服务。项目经理对服务质量负总责，"
        "所有交付成果须经内部复核后方可提交客户。驻场人员排班采用主备轮换机制，"
        "法定节假日安排值班人员，确保客户随时可联系到负责人；每月提交一次服务报告，"
        "每季度开展一次满意度回访，形成书面记录归档备查。"
    )
    document.add_paragraph(
        "服务期内如遇政策变化，我方将在五个工作日内出具影响分析说明，并同步调整实施方案；"
        "对客户提出的临时性需求，承诺两小时内响应、二十四小时内给出处理意见。"
        "项目团队实行双人复核制，重要申报资料由项目经理与质控负责人共同签字确认。"
    )
    document.add_heading("1.1 人员配置", level=2)
    document.add_paragraph(
        "项目团队由一名项目经理、两名注册税务师与一名助理组成，全部具备三年以上行业经验，"
        "其中项目经理须持有税务师资格并有银行或烟草行业服务经历。团队实行每周例会制度，"
        "同步项目进度与风险事项，确保人员投入与工作量匹配。"
    )
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "岗位"
    table.cell(0, 1).text = "人数"
    table.cell(1, 0).text = "项目经理"
    table.cell(1, 1).text = "1"
    document.save(path)
    return path


def make_evidence_docx(path: Path) -> Path:
    from docx import Document

    document = Document()
    document.add_heading("资格证明文件", level=1)
    document.add_paragraph(
        "营业执照复印件、税务师事务所执业证书、法定代表人身份证明、近三年审计报告、"
        "社保缴纳证明与信用中国查询截图，均加盖公司公章，按资格要求顺序装订，"
        "原件备查。上述材料用于证明我方满足招标文件规定的资格条件，"
        "如有不实由我方承担全部责任。"
    )
    document.save(path)
    return path


@pytest.fixture()
def sample_pdf(tmp_path) -> Path:
    return make_text_pdf(tmp_path / "招标文件.pdf")


@pytest.fixture()
def sample_docx(tmp_path) -> Path:
    return make_text_docx(tmp_path / "投标文件.docx")
