# About this build

This documentation was built on **2026-12-24 12:05 UTC** from commit fd72801 on branch main, for **openloops 0.1.265** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | fd72801eab056364db450d735499c6fef63d8c3a |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51580660474                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | fd72801eab056364db450d735499c6fef63d8c3a (in the history of the built commit) |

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

Latest release: 0.1.265, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout fd72801eab056364db450d735499c6fef63d8c3a
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
