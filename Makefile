PY ?= python

.PHONY: setup test run eval serve clean
setup:
	$(PY) -m pip install -r requirements.txt
test:
	$(PY) -m unittest discover -s tests -v
run:
	$(PY) -m sentinel run-all --incidents incidents --out out
eval:
	$(PY) -m sentinel eval --incidents incidents --out out
serve:
	$(PY) -m sentinel serve --out out --incidents incidents
clean:
	rm -rf out
