# Build the ENDFview documentation: make html, then open _build/html/index.html

SPHINXBUILD ?= python -m sphinx
SOURCEDIR    = .
BUILDDIR     = _build

.PHONY: help clean Makefile

help:
	@$(SPHINXBUILD) -M help "$(SOURCEDIR)" "$(BUILDDIR)"

clean:
	rm -rf "$(BUILDDIR)"

%: Makefile
	@$(SPHINXBUILD) -M $@ "$(SOURCEDIR)" "$(BUILDDIR)"
