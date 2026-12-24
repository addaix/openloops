# About this build

This documentation was built on **2026-12-24 16:06 UTC** from commit c05b556 on branch main, for **openloops 0.1.270** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.270) is ahead of the latest release on PyPI (0.1.269): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c05b556773caeaf644e5347d8e10c7b6b29b4016 |
| Branch              | main                                     |
| Tags at this commit | 0.1.270                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 51619251974                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c358825e0b55edcd577c9fc66856ba9c3325cb58 (in the history of the built commit) |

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

Latest release: 0.1.269, older than the documented version (0.1.270).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout c05b556773caeaf644e5347d8e10c7b6b29b4016
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
