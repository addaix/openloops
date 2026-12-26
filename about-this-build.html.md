# About this build

This documentation was built on **2026-12-26 12:03 UTC** from commit b85f59c on branch main, for **openloops 0.1.314** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b85f59cd15b79c378bf6a2be768bb18c1a95e7ad |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51944305045                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b85f59cd15b79c378bf6a2be768bb18c1a95e7ad (in the history of the built commit) |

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

Latest release: 0.1.314, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout b85f59cd15b79c378bf6a2be768bb18c1a95e7ad
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
