SHELL := /bin/sh
PYTHON ?= python3
MARKET ?= var/market
ARCHIVE ?= var/archive
TRAIN ?= var/train
HOLDOUT ?= var/holdout
DEMO ?= var/demo
BUNDLE ?= $(DEMO)
REPORT ?=
REVIEW_FILE ?=
REPEATS ?= 3
BROWSER_SHOT ?= var/replay.png
CARGO ?= cargo
TAG ?=
PACKAGE ?= var/release
.DEFAULT_GOAL := build

.PHONY: bootstrap doctor build test demo bench acceptance verify docs release ingest replay-market train holdout stress verify-ledger verify-holdout browser

bootstrap: doctor build

doctor:
	@command -v git
	@command -v $(PYTHON)
	@command -v $(CARGO)
	@$(PYTHON) -c 'import sys; sys.exit("Python 3.11 or greater required") if sys.version_info < (3, 11) else print(sys.version.split()[0])'
	@rustc --version
	@$(PYTHON) -c 'import shutil; s=shutil.disk_usage("."); print("Filesystem free bytes:", s.free); assert s.free > 600_000_000'

build:
	$(CARGO) build --release --locked

test: build
	$(CARGO) fmt --check
	$(CARGO) test --locked
	$(PYTHON) -m unittest discover -s tests -p 'check_*.py'

demo: build
	$(PYTHON) research/demo.py --output "$(DEMO)"

bench: build
	$(PYTHON) research/demo.py --bench "$(REPEATS)"

verify: build
	$(PYTHON) research/verify.py "$(BUNDLE)" --same-source

acceptance: test demo
	$(PYTHON) research/verify.py "$(DEMO)" --same-source
	$(PYTHON) research/negative.py "$(DEMO)" --output "$$(dirname "$(DEMO)")/negative-results.json"

browser:
	@mkdir -p "$$(dirname "$(BROWSER_SHOT)")"
	node tests/browser.cjs "$(DEMO)/spot-foundry.html" "$(BROWSER_SHOT)" "$(REPORT)" "$(REVIEW_FILE)"

ingest:
	$(PYTHON) research/ingest.py --output "$(MARKET)" --cache "$(ARCHIVE)"

replay-market: build
	$(PYTHON) research/campaign.py replay-market --market "$(MARKET)"

train: build
	$(PYTHON) research/campaign.py train --market "$(MARKET)" --output "$(TRAIN)"

holdout: build
	$(PYTHON) research/campaign.py holdout --market "$(MARKET)" --frozen "$(TRAIN)/frozen.json" --output "$(HOLDOUT)"

stress: build
	$(PYTHON) research/campaign.py stress --market "$(MARKET)" --frozen "$(TRAIN)/frozen.json"

verify-ledger: verify

verify-holdout: build
	$(PYTHON) research/verify.py "$(HOLDOUT)" --market "$(MARKET)"

docs:
	@set -e; for source in docs/diagrams/*.dot; do dot -Tsvg "$$source" -o "$${source%.dot}.svg"; done

release: verify
	$(PYTHON) research/package.py "$(TAG)" "$(DEMO)" "$(PACKAGE)"

TRADES ?= var/trades
TRADE_AUDIT ?= var/trade-audit.json
DELISTING_ARCHIVES ?= var/delisting-archives
DELISTING ?= var/delisting
OBSERVED ?= var/observed
BOOK ?= var/book/BTCUSDT-2026-11-01T00.parquet
BOOK_HOUR ?= 0

.PHONY: trade-audit verify-trade-audit replay-delisting verify-delisting replay-observed verify-observed

trade-audit:
	$(PYTHON) research/trade_audit.py --market "$(MARKET)" --cache "$(TRADES)" --output "$(TRADE_AUDIT)"

verify-trade-audit:
	$(PYTHON) research/trade_audit.py --verify --market "$(MARKET)" --cache "$(TRADES)" --output "$(TRADE_AUDIT)"

replay-delisting: build
	$(PYTHON) research/delisting.py --cache "$(DELISTING_ARCHIVES)" --output "$(DELISTING)"

verify-delisting: build
	$(PYTHON) research/delisting.py --verify --cache "$(DELISTING_ARCHIVES)" --output "$(DELISTING)"

replay-observed: build
	$(PYTHON) research/observed.py --parquet "$(BOOK)" --output "$(OBSERVED)" --hour "$(BOOK_HOUR)"

verify-observed: build
	$(PYTHON) research/observed.py --verify --parquet "$(BOOK)" --output "$(OBSERVED)" --hour "$(BOOK_HOUR)"

REVIEW ?= var/holdout-review.json
COMPARISON ?= continuation-137
PAIR ?= BTCUSDT
AUDIT_END ?= 2025-05-08

.PHONY: export-review

export-review: build
	$(PYTHON) research/review.py --holdout "$(HOLDOUT)" --market "$(MARKET)" --output "$(REVIEW)" --comparison "$(COMPARISON)" --pair "$(PAIR)" --audit-end "$(AUDIT_END)"
