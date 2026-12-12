# Convenience targets. On Windows use `make` from Git Bash / MSYS2, or run the
# underlying commands directly (they are all plain Python/Django commands).
PYTHON ?= python
VENV   ?= .venv
ifeq ($(OS),Windows_NT)
BIN := $(VENV)/Scripts
else
BIN := $(VENV)/bin
endif

.PHONY: help install dev test lint format run enrich docker-build docker-up docker-down

help:
	@echo "install       Create .venv and install runtime + dev dependencies"
	@echo "test          Run the test suite"
	@echo "lint          Run ruff"
	@echo "format        Auto-format with ruff"
	@echo "run           Start the development server on :8000"
	@echo "enrich        Rebuild data/stations.json from the OPIS CSV"
	@echo "docker-build  Build the production image"
	@echo "docker-up     Run the stack (API + Redis) with docker compose"

install:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/python -m pip install -r requirements-dev.txt

test:
	$(BIN)/python -m pytest

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

run:
	$(BIN)/python manage.py runserver 0.0.0.0:8000

enrich:
	$(BIN)/python manage.py enrich_stations

docker-build:
	docker build -t spotter-fuel:latest .

docker-up:
	docker compose up --build

docker-down:
	docker compose down
