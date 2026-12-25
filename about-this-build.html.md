# About this build

This documentation was built on **2026-12-25 22:22 UTC** from commit deaefb4 on branch main, for **openloops 0.1.298** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.298) is behind the latest release on PyPI (0.1.299): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | deaefb40e74dd7f967082d6c4e46e0d218ad9b4c |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51856284508                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | deaefb40e74dd7f967082d6c4e46e0d218ad9b4c (in the history of the built commit) |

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

Latest release: 0.1.299, newer than the documented version (0.1.298).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout deaefb40e74dd7f967082d6c4e46e0d218ad9b4c
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
