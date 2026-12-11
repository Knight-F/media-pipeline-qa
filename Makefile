PYTHON ?= python3
OUT ?= build/demo

.PHONY: test demo
test:
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PYTHON) -m pytest -q

demo:
	$(PYTHON) -m examples.demo "$(OUT)"
