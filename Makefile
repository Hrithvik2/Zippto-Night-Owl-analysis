PY ?= .venv/bin/python

.PHONY: setup all pipeline analysis report test dashboard

setup:
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt

all: pipeline analysis report test

pipeline:        ## raw -> clean parquet, DQ log, the 12 answers
	$(PY) src/pipeline.py

analysis:        ## unit economics, experiment, bonus
	$(PY) src/unit_economics.py
	$(PY) src/experiment.py
	$(PY) src/bonus.py

report:          ## figures + PDF
	$(PY) src/figures.py
	$(PY) src/build_report.py

test:
	$(PY) -m pytest -q

dashboard:
	python3 run.py dashboard
