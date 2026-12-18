PY := .venv/bin/python
PIP := .venv/bin/pip

.PHONY: install run dev test verify backup restore seed-import ocr

install:
	$(PIP) install -r requirements.txt

ocr:
	mkdir -p tools/bin
	swiftc -O -o tools/bin/kbocr tools/kbocr.swift -framework Vision -framework AppKit

run:
	$(PY) -m uvicorn app.main:app --host $${KB_HOST:-0.0.0.0} --port $${KB_PORT:-8000}

dev:
	$(PY) -m uvicorn app.main:app --host 127.0.0.1 --port $${KB_PORT:-8000} --reload

test:
	$(PY) -m pytest -q

verify:
	$(PY) scripts/verify_m0.py

backup:
	$(PY) scripts/backup.py

# 用法：make restore BACKUP=data/backups/20261215-1030
restore:
	$(PY) scripts/restore.py $(BACKUP)

seed-import:
	$(PY) scripts/import_seed.py
