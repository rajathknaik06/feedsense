.PHONY: install test lint train golden run up down smoke
install:   ## python + node dependencies
	pip install -r requirements-dev.txt && npm install
test:      ## 40 python tests + 16 javascript tests
	python -m pytest && npm test
lint:
	ruff check .
train:     ## re-train + evaluate (writes models/ and reports/), then refresh fixtures
	python -m feedsense.train && python scripts/make_golden.py && python scripts/make_demo_samples.py
run:       ## http://localhost:8000  (SQLite, open API: development only)
	python -m feedsense
up:
	docker compose up --build -d
down:
	docker compose down
smoke:
	scripts/smoke_test.sh http://localhost:8000 $(FEEDSENSE_API_KEY)
