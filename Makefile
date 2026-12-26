.PHONY: setup install run sim check test visual types jscheck lint format e2e
# Módulos con tipos estrictos. El resto se incorpora al tocarlo (ver docs/roadmap.md).
TYPED = src/proxies src/impresora $(addprefix src/impresion/,printer storage pricing maintenance \
	agent.py api/games.py desktop.py session.py system.py domain/profiles.py domain/design.py images/quality.py images/raster.py layout/compose.py layout/split.py \
	$(addprefix importers/,catalog.py decks.py gather.py improve.py links.py resolve.py word.py written.py))
PY = .venv/bin/python

setup:
	uv sync --frozen
install: setup
	.venv/bin/impresion --desktop
run: setup
	.venv/bin/impresion
sim: setup
	.venv/bin/impresion --simulate

# Todo lo que debe pasar antes de dar un cambio por terminado, sin navegador. Admite make -j.
check: lint types jscheck test visual
lint:
	$(PY) -m ruff check src tests
	$(PY) -m ruff format --check src/impresion tests/unit tests/integration tests/e2e
types:
	$(PY) -m mypy --follow-imports=silent $(TYPED)
jscheck:
	node tests/js/ui_pure.test.mjs
	node tests/js/deck.test.mjs
	for file in src/impresion/web/*.js; do node --check "$$file" || exit 1; done
test:
	$(PY) -m pytest -q --ignore tests/visual
visual: visual-storm visual-planechase
visual-%:
	$(PY) -m pytest -q tests/visual -k $*
format:
	$(PY) -m ruff format src/impresion tests/unit tests/integration tests/e2e

# Navegador con simulador y datos sintéticos. Levanta y cierra sus propios servidores.
e2e: tests/e2e/node_modules
	node tests/e2e/run.cjs
tests/e2e/node_modules: tests/e2e/package-lock.json
	cd tests/e2e && npm ci --no-audit --no-fund
	cd tests/e2e && npx playwright install chromium
