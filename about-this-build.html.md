# About this build

This documentation was built on **2026-12-18 15:31 UTC** from commit 4c5b217 on branch main, for **openloops 0.1.252** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.252) is behind the latest release on PyPI (0.1.253): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 4c5b217120ddce86c3a044f3f6ac78b333b7eeff |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 50326796978                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 4c5b217120ddce86c3a044f3f6ac78b333b7eeff (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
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

Latest release: 0.1.253, newer than the documented version (0.1.252).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 4c5b217120ddce86c3a044f3f6ac78b333b7eeff
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
