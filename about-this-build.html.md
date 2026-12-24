# About this build

This documentation was built on **2026-12-24 17:20 UTC** from commit cd5731a on branch main, for **openloops 0.1.276** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.276) is ahead of the latest release on PyPI (0.1.275): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | cd5731a6f817096007bb9c020b534dd9006e130b |
| Branch              | main                                     |
| Tags at this commit | 0.1.276                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51632499955                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 29146d85b10ffabafc9d3bbac07c7ca0dd1169db (in the history of the built commit) |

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

Latest release: 0.1.275, older than the documented version (0.1.276).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout cd5731a6f817096007bb9c020b534dd9006e130b
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
