# About this build

This documentation was built on **2026-12-18 16:46 UTC** from commit 74a883f on branch main, for **openloops 0.1.254** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.254) is ahead of the latest release on PyPI (0.1.253): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 74a883fcbedbe329fa375a6113066d4af7a7ba55 |
| Branch              | main                                     |
| Tags at this commit | 0.1.254                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 50340914619                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 057dab78a39dfea01d9b9aeab53d5adc158c0a20 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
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

Latest release: 0.1.253, older than the documented version (0.1.254).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 74a883fcbedbe329fa375a6113066d4af7a7ba55
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
