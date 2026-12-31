# About this build

This documentation was built on **2026-12-31 19:28 UTC** from commit 7f4ed17 on branch main, for **openloops 0.1.340** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.340) is behind the latest release on PyPI (0.1.341): `pip install openloops` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 7f4ed17d7f46c53d43c4008a7c98782fab117098 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 53024682981                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 7f4ed17d7f46c53d43c4008a7c98782fab117098 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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

Latest release: 0.1.341, newer than the documented version (0.1.340).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 7f4ed17d7f46c53d43c4008a7c98782fab117098
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
