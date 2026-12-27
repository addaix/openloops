# About this build

This documentation was built on **2026-12-27 21:42 UTC** from commit b1aef98 on branch main, for **openloops 0.1.334** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.334) is behind the latest release on PyPI (0.1.335): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | b1aef9820ff3b49ab9aac291a0677f92ef4c6401 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 52175060238                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | b1aef9820ff3b49ab9aac291a0677f92ef4c6401 (in the history of the built commit) |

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

Latest release: 0.1.335, newer than the documented version (0.1.334).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout b1aef9820ff3b49ab9aac291a0677f92ef4c6401
pip install "epythet==0.2.33"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
