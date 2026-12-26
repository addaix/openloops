# About this build

This documentation was built on **2026-12-26 10:12 UTC** from commit 48df672 on branch main, for **openloops 0.1.311** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.311) is behind the latest release on PyPI (0.1.312): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 48df67225d3e6f03914c412b27e3ab49bae58f6e |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51932458439                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 48df67225d3e6f03914c412b27e3ab49bae58f6e (in the history of the built commit) |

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

Latest release: 0.1.312, newer than the documented version (0.1.311).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 48df67225d3e6f03914c412b27e3ab49bae58f6e
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
