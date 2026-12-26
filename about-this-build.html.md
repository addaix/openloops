# About this build

This documentation was built on **2026-12-26 09:40 UTC** from commit caf6af6 on branch main, for **openloops 0.1.310** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.310) is behind the latest release on PyPI (0.1.311): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | caf6af64adeaa9a0c9f6860602ebc11c87c4bbce |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51928894294                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | caf6af64adeaa9a0c9f6860602ebc11c87c4bbce (in the history of the built commit) |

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

Latest release: 0.1.311, newer than the documented version (0.1.310).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout caf6af64adeaa9a0c9f6860602ebc11c87c4bbce
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
