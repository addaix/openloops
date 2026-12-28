# About this build

This documentation was built on **2026-12-28 02:37 UTC** from commit afc7ac0 on branch main, for **openloops 0.1.336** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | afc7ac0f014f04703102a391d052301aabcb975b |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 52210096596                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | afc7ac0f014f04703102a391d052301aabcb975b (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.33  |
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

Latest release: 0.1.336, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout afc7ac0f014f04703102a391d052301aabcb975b
pip install "epythet==0.2.33"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
