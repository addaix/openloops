# About this build

This documentation was built on **2026-12-29 00:34 UTC** from commit d0d73b4 on branch main, for **openloops 0.1.337** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.337) is behind the latest release on PyPI (0.1.338): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | d0d73b4084c351d427f730bca816efd8a90963f5 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 52416793665                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | d0d73b4084c351d427f730bca816efd8a90963f5 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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

Latest release: 0.1.338, newer than the documented version (0.1.337).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout d0d73b4084c351d427f730bca816efd8a90963f5
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
