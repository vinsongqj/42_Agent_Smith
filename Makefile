.PHONY: install run lint format clean fclean re

install:
	uv sync

run:
	uv run sandbox

lint:
	uv run flake8 .
	uv run mypy .

format:
	uv run ruff format .
	uv run ruff check .

clean:
	find . -type d -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -not -path "./.venv/*" -exec rm -rf {} +
	rm -rf .ruff_cache

fclean: clean
	rm -rf .venv
	rm -rf dist build
	find . -type d -name "*.egg-info" -not -path "./.venv/*" -prune -exec rm -rf {} +

re: fclean install