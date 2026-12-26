# About this build

This documentation was built on **2026-12-26 17:32 UTC** from commit 236c63e on branch main, for **openloops 0.1.322** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.322) is behind the latest release on PyPI (0.1.323): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 236c63e1908f273487aa997d4caea2cae719631c |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51982341130                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 236c63e1908f273487aa997d4caea2cae719631c (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #006d67                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.1.323, newer than the documented version (0.1.322).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 236c63e1908f273487aa997d4caea2cae719631c
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
