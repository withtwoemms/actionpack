# actionpack development commands. Dependencies are managed by uv.

PROJECTNAME := actionpack
PYTHON ?= 3.13
SUPPORTED_PYTHONS := 3.8 3.9 3.10 3.11 3.12 3.13 3.14
UV_VENV ?= .$(PROJECTNAME)-$(PYTHON)
DEPS_INSTALLED := $(UV_VENV)/.deps-installed
TESTDIR := tests/
TESTNAME ?=
COVERAGE ?= true

export UV_PROJECT_ENVIRONMENT = $(UV_VENV)

.DEFAULT_GOAL := help

.PHONY: help
help:
	@echo "actionpack development commands"
	@echo ""
	@echo "  install       Sync the package and test extras into $(UV_VENV)"
	@echo "  test          Run tests (PYTHON=X.Y selects the interpreter)"
	@echo "  test-all      Run tests on every supported Python version"
	@echo "  coverage      Print the coverage report"
	@echo "  build         Build source and wheel distributions into dist/"
	@echo "  clean         Remove build artifacts, caches, and virtualenvs"
	@echo ""
	@echo "Variables: PYTHON=$(PYTHON) UV_VENV=$(UV_VENV) TESTNAME=$(TESTNAME) COVERAGE=$(COVERAGE)"

${DEPS_INSTALLED}: pyproject.toml uv.lock
	@uv sync --python $(PYTHON) --extra test
	@touch $@

.PHONY: install
install: ${DEPS_INSTALLED}

.PHONY: test
test: ${DEPS_INSTALLED}
ifeq ($(COVERAGE),true)
	@uv run --python $(PYTHON) --extra test coverage run -m pytest $(if $(TESTNAME),$(TESTNAME),$(TESTDIR)) -q
	@uv run --python $(PYTHON) --extra test coverage report -m
	@uv run --python $(PYTHON) --extra test coverage xml
else
	@uv run --python $(PYTHON) --extra test -m pytest $(if $(TESTNAME),$(TESTNAME),$(TESTDIR)) -q
endif

.PHONY: test-all
test-all:
	@for pyver in $(SUPPORTED_PYTHONS); do \
		echo "=== Python $$pyver ==="; \
		uv run --python $$pyver --extra test -m pytest $(TESTDIR) -q || exit 1; \
	done

.PHONY: coverage
coverage: ${DEPS_INSTALLED}
	@uv run --python $(PYTHON) --extra test coverage report -m
	@uv run --python $(PYTHON) --extra test coverage html
	@echo "HTML report at htmlcov/index.html"

.PHONY: build
build:
	@uv build

.PHONY: clean
clean:
	@rm -rf dist/ build/ *.egg-info/ htmlcov/ .pytest_cache/ .uv_cache/
	@rm -rf .actionpack-*
	@rm -f coverage.xml .coverage
	@find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@echo "Clean complete."
