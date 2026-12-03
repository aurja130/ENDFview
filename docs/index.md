# ENDFview documentation

ENDFview is a graphical browser for ENDF-6, PENDF and GENDF files built on the
ENDFtk Python bindings. It shows what data a file contains and what ENDFtk
calls it, plots any array or covariance matrix, and writes the Python code that
reproduces whatever it shows.

![ENDFview with the Pu-239 fission cross section selected](images/details.png)

## Contents

| Document | For |
|---|---|
| [Installation](installation.md) | requirements, starting ENDFview, building this documentation |
| [User guide](user-guide.md) | starting ENDFview, browsing, plotting, covariances, exporting |
| [Python code](python-code.md) | the code ENDFview generates and how to use it in your own scripts |
| [Covariances](covariance.md) | how covariance matrices are built from the ENDF data, and what is left out |
| [Developer guide](developer-guide.md) | how ENDFview is organised and how to extend or test it |
| [ENDFtk issues](endftk-issues.md) | problems in ENDFtk found while building ENDFview |
| [API reference](api.md) | the modules, classes and functions of ENDFview |

```{toctree}
:maxdepth: 2
:hidden:

installation
user-guide
python-code
covariance
developer-guide
api
endftk-issues
```
