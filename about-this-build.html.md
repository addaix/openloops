# About this build

This documentation was built on **2026-12-26 12:26 UTC** from commit 30b1ab9 on branch main, for **openloops 0.1.316** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.316) is behind the latest release on PyPI (0.1.317): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 30b1ab9fd0b1d857840d4400e51c3da3b9729957 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51946853149                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 30b1ab9fd0b1d857840d4400e51c3da3b9729957 (in the history of the built commit) |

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

Latest release: 0.1.317, newer than the documented version (0.1.316).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 30b1ab9fd0b1d857840d4400e51c3da3b9729957
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
