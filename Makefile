PYTHON ?= python
SOURCES = src tests

.PHONY: help install lint format test check typecheck example clean

help:
	@echo "make install    install evidonto in editable mode with the dev tools"
	@echo "make lint       ruff check and format check"
	@echo "make format     apply ruff fixes and formatting"
	@echo "make test       run the test suite"
	@echo "make check      lint + test (what CI runs)"
	@echo "make typecheck  mypy (not enforced in CI yet)"
	@echo "make example    run the whole pipeline on examples/airline in a temporary folder"
	@echo "make clean      remove caches and build artifacts"

install:
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	ruff check $(SOURCES)
	ruff format --check $(SOURCES)

format:
	ruff check --fix $(SOURCES)
	ruff format $(SOURCES)

test:
	$(PYTHON) -m pytest

check: lint test

typecheck:
	mypy src

example:
	@set -e; tmp=$$(mktemp -d); \
	cp -R examples/airline "$$tmp/airline"; \
	cd "$$tmp/airline"; \
	evidonto ingest; \
	evidonto propose; \
	evidonto review accept --all --note "make example"; \
	evidonto build; \
	evidonto validate; \
	evidonto report trace; \
	evidonto bench compare reference/reference-ontology.ttl; \
	echo; echo "output: $$tmp/airline/build"

clean:
	rm -rf dist .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage coverage.xml
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
