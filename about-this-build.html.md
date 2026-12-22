# About this build

This documentation was built on **2026-12-22 02:16 UTC** from commit fe1fbd5 on branch main, for **openloops 0.1.259** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | fe1fbd58844ef11a697a1bc07a417db19d1ba8d6 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 50951661981                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | fe1fbd58844ef11a697a1bc07a417db19d1ba8d6 (in the history of the built commit) |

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

Latest release: 0.1.259, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout fe1fbd58844ef11a697a1bc07a417db19d1ba8d6
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
