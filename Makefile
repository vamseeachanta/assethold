.PHONY: install install-dev test lint format clean

install:
	uv pip install -e .

install-dev:
	uv pip install -e .[dev]

test:
	pytest -n auto --dist loadscope

lint:
	flake8 .
	mypy .

format:
	black .
	isort .

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name ".pytest_cache" -prune -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -prune -exec rm -rf {} +
