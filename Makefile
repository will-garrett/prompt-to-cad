.PHONY: install install-sculta demo test lint ci

PYTHON ?= python3
SCULTA_PREFIX ?= $(CURDIR)/.tools/sculta
export PATH := $(SCULTA_PREFIX)/bin:$(PATH)
export SCULTA_BIN ?= $(SCULTA_PREFIX)/bin/sculta

install-sculta:
	bash scripts/install_sculta.sh

install: install-sculta
	$(PYTHON) -m pip install -e ".[dev]"

demo: install-sculta
	$(PYTHON) -m pip install -e ".[dev]" >/dev/null
	CADGEN_CRITIQUE_MODE=offline $(PYTHON) cli.py \
		--prompt "L-bracket, 60x40x30mm, 4mm wall thickness, two 5mm mounting holes centered on the base" \
		--out output/part1 \
		--critique offline \
		--max-iters 3

test: install-sculta
	$(PYTHON) -m pip install -e ".[dev]" >/dev/null
	CADGEN_CRITIQUE_MODE=offline SCULTA_BIN="$(SCULTA_BIN)" $(PYTHON) -m pytest -q

ci: test demo
