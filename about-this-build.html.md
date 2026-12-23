# About this build

This documentation was built on **2026-12-23 18:24 UTC** from commit a2d27d3 on branch main, for **openloops 0.1.263** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.263) is behind the latest release on PyPI (0.1.264): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a2d27d3f2b124ada5df0c4a4436cc43012b08dae |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51405241066                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | a2d27d3f2b124ada5df0c4a4436cc43012b08dae (in the history of the built commit) |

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

Latest release: 0.1.264, newer than the documented version (0.1.263).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout a2d27d3f2b124ada5df0c4a4436cc43012b08dae
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
