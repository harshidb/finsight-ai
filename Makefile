VENV ?= .venv
PY := $(VENV)/bin/python
API_PORT ?= 8000
UI_PORT ?= 8501

.PHONY: install api ui test integration lint typecheck check

install:
	python3 -m venv $(VENV) || true
	$(PY) -m pip install -e ".[dev,yahoo,vector]"

api:
	$(PY) -m uvicorn backend.api.main:app --host 127.0.0.1 --port $(API_PORT)

ui:
	API_URL=http://127.0.0.1:$(API_PORT) $(PY) -m streamlit run frontend/app.py --server.port $(UI_PORT)

test:
	$(PY) -m pytest

integration:
	$(PY) -m pytest -m integration -rs

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

typecheck:
	$(PY) -m mypy backend frontend

check: lint typecheck test
