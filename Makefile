# CrimeRadar data pipeline. Run `make help` to see the commands.
# Settings come from .env if it exists (copy .env.example).
-include .env
DATA_DIR ?= data
export CRIMERADAR_DATA_DIR := $(DATA_DIR)
export SOCRATA_APP_TOKEN CRIMERADAR_YEARS_BACK CRIMERADAR_WINDOW_DAYS

PY ?= .venv/bin/python
DBT ?= .venv/bin/dbt
DBT_ARGS := --project-dir transform --profiles-dir transform

.PHONY: help setup ingest full-refresh transform export charts refresh test docs status

help:
	@echo "make setup         create .venv and install everything (once)"
	@echo "make refresh       ingest + transform + export + charts (run daily)"
	@echo "make ingest        download new data (last 90 days, or everything if needed)"
	@echo "make full-refresh  re-download all history"
	@echo "make transform     build and test the dbt models in DuckDB"
	@echo "make export        write CSVs for Tableau and Parquet files for the app"
	@echo "make charts        draw the presentation charts"
	@echo "make test          run the Python and dbt tests"
	@echo "make docs          open dbt docs with the lineage graph at localhost:8080"
	@echo "make status        show what is stored locally"

setup:
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements.txt

ingest:
	$(PY) -m pipeline ingest

full-refresh:
	$(PY) -m pipeline ingest --full

transform:
	mkdir -p $(DATA_DIR)/warehouse
	$(DBT) build $(DBT_ARGS)

export:
	$(PY) -m pipeline export

charts:
	$(PY) -m pipeline charts

refresh: ingest transform export charts

test:
	$(PY) -m pytest -q

docs:
	mkdir -p $(DATA_DIR)/warehouse
	$(DBT) docs generate $(DBT_ARGS)
	$(DBT) docs serve $(DBT_ARGS) --port 8080

status:
	$(PY) -m pipeline status
