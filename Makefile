export PYTHONPATH := src
.PHONY: install data train release serve test lint demo zip
install:
	pip install -r requirements-dev.txt
data:
	python -m recsys.cli ingest && python -m recsys.cli features
train:
	python -m recsys.cli train
release:  ## register the latest model; then approve + promote by hand
	python -m recsys.cli register
shop:
	streamlit run app/streamlit_app.py
serve:
	uvicorn recsys.serving.main:app --port 8000 --no-access-log
test:
	pytest --cov=src --cov-report=term-missing
lint:
	ruff check src tests scripts && mypy src
demo:
	python scripts/simulate_traffic.py && python -m recsys.cli analytics && python -m recsys.cli monitor
