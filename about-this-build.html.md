# About this build

This documentation was built on **2026-12-25 22:37 UTC** from commit 009e72c on branch main, for **openloops 0.1.300** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.300) is behind the latest release on PyPI (0.1.301): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 009e72c8aefbdc59f5e2b40b63d7a3453417a47b |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51857986589                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 009e72c8aefbdc59f5e2b40b63d7a3453417a47b (in the history of the built commit) |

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

Latest release: 0.1.301, newer than the documented version (0.1.300).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 009e72c8aefbdc59f5e2b40b63d7a3453417a47b
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
