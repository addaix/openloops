# About this build

This documentation was built on **2026-12-24 17:34 UTC** from commit a0aa1e9 on branch main, for **openloops 0.1.277** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.277) is behind the latest release on PyPI (0.1.278): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a0aa1e9e06a9d1ab12481e8a16cf4d97965dc81e |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51634666767                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | a0aa1e9e06a9d1ab12481e8a16cf4d97965dc81e (in the history of the built commit) |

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

Latest release: 0.1.278, newer than the documented version (0.1.277).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout a0aa1e9e06a9d1ab12481e8a16cf4d97965dc81e
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
