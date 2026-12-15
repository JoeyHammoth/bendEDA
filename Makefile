# SPDX-License-Identifier: Apache-2.0
# One-command entry points. Everything here must work on a clean machine with a
# Python 3.12+ interpreter and no network access.

PY ?= python

.PHONY: help install test lint hygiene validate site-check layout-check demo-gif vectors bend-fetch eda-gates reproduce-images all clean

help:
	@echo "make install     install the package in editable mode with dev extras"
	@echo "make test        run the unit tests (stdlib unittest)"
	@echo "make lint        ruff + mypy, if installed"
	@echo "make hygiene     secrets, licence headers, whitespace, oracle absence, DCO"
	@echo "make validate    validate schemas and task packages"
	@echo "make site-check  structural checks on the GitHub Pages site"
	@echo "make layout-check  layout at four widths and both themes (needs node and Chrome)"
	@echo "make demo-gif    redraw the README GIF (needs Chrome and Pillow)"
	@echo "make vectors     compile the fixture and run the L1 trace gate (needs bun)"
	@echo "make eda-gates   the three gates the tools runner runs (needs bun and Docker)"
	@echo "make reproduce-images  build the bend image twice, compare its layers and docker/layers.lock"
	@echo "make all         test + hygiene + validate + site-check"

install:
	$(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m unittest discover -s tests -v

lint:
	-$(PY) -m ruff check .
	-$(PY) -m mypy bendeda

hygiene:
	$(PY) tools/check_secrets.py .
	$(PY) tools/check_license_headers.py .
	$(PY) tools/check_whitespace.py .
	$(PY) tools/check_links.py .
	$(PY) tools/check_base_pins.py
	$(PY) tools/check_layer_citations.py .
	$(PY) tools/check_oracle_absence.py .

validate:
	$(PY) -m bendeda validate --all

site-check:
	$(PY) tools/check_site.py site
	$(PY) tools/make_banner.py --check
	$(PY) tools/make_demo.py --check

# Not part of `site-check`: it needs Node and a Chrome binary, and it exits 3 rather
# than passing when either is missing.
layout-check:
	node tools/check_layout.mjs

# Not part of `site-check`: a GIF needs a Chrome binary and Pillow, and its bytes
# depend on the encoder, so it is reviewed by eye rather than compared.
demo-gif:
	$(PY) tools/make_demo_gif.py

bend-fetch:
	$(PY) tools/fetch_bend.py

eda-gates: bend-fetch
	$(PY) tools/eda_gates.py

# The one image small enough to build twice on a laptop. The suite image is checked the
# same way where the export works; on a host where it stalls, the check exits 3 rather
# than claiming a pass. Staging first: docker/archives/README.md has the digest-checked
# download.
reproduce-images:
	$(PY) tools/check_image_reproducible.py docker/Dockerfile.bend --tag bendeda/reproduce-check-bend \
		--baseline docker/layers.lock

vectors: bend-fetch
	$(PY) -m bendeda conformance compile 		--model experiments/fixtures/toy_counter/model.bend --out .bend-cache/out/model.mjs
	$(PY) -m bendeda conformance trace --module .bend-cache/out/model.mjs --cycles 24
	$(PY) -m bendeda conformance trace --module .bend-cache/out/model.mjs --cycles 24 --inject-offset 1

all: test hygiene validate site-check

clean:
	rm -rf .mypy_cache .ruff_cache build dist *.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
