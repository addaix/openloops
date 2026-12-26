# About this build

This documentation was built on **2026-12-26 07:49 UTC** from commit f4c1085 on branch main, for **openloops 0.1.305** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.305) is behind the latest release on PyPI (0.1.306): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | f4c10854ba64108c70c970f784f71ef6a075e529 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51917194927                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | f4c10854ba64108c70c970f784f71ef6a075e529 (in the history of the built commit) |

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

Latest release: 0.1.306, newer than the documented version (0.1.305).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout f4c10854ba64108c70c970f784f71ef6a075e529
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
