# Installation

## Requirements

- the [ENDFtk](https://github.com/njoy/ENDFtk) Python bindings on the Python
  path; ENDFtk is not on PyPI, so build it as described in its README
- Python 3.10 or newer
- PySide6, matplotlib and numpy

```
python -m pip install -r requirements.txt
```

If `import ENDFtk` fails, add the ENDFtk build directory to `PYTHONPATH` (see
the ENDFtk README). The `tools` module built alongside ENDFtk must be
importable as well.

## Starting ENDFview

From the ENDFview directory:

```
python endfview.py [--gendf] [FILE ...]
```

For example, with the example files of an ENDFtk checkout:

```
python endfview.py path/to/ENDFtk/examples/resources/n-Pu239.endf
python endfview.py path/to/ENDFtk/python/test/resources/n-092_U_235.gendf
```

Files ending in `.gendf` or `.gend` are opened as GENDF; use `--gendf` for
other GENDF files such as NJOY `tape50` output.

To start ENDFview as `endfview` from any directory, put a launcher on your
`PATH` (for example `~/.local/bin/endfview`) that runs it with the Python
installation that has ENDFtk:

```sh
#!/bin/sh
exec /path/to/python-with-endftk /path/to/ENDFview/endfview.py "$@"
```

## Building this documentation

The documentation is a Sphinx project in `docs`, written in Markdown and read
with MyST-Parser. Install the tools and build the HTML pages:

```
python -m pip install -r docs/requirements.txt
python -m sphinx -b html docs docs/_build/html
```

or, inside `docs`, `make html`. Open `docs/_build/html/index.html` in a
browser.

The API reference is generated from the docstrings of the ENDFview modules.
ENDFtk, PySide6 and matplotlib are replaced by stand-ins while building, so
only Sphinx, MyST-Parser, the Read the Docs theme and numpy are needed.
