# About this build

This documentation was built on **2026-12-16 09:32 UTC** from commit 8c9593e on branch main, for **openloops 0.1.248** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.248) is behind the latest release on PyPI (0.1.249): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 8c9593e2fa7a02157dfa4634cd3bedc73af70613 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 49764256306                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 8c9593e2fa7a02157dfa4634cd3bedc73af70613 (in the history of the built commit) |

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

Latest release: 0.1.249, newer than the documented version (0.1.248).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 8c9593e2fa7a02157dfa4634cd3bedc73af70613
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
