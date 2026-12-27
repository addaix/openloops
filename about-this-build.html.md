# About this build

This documentation was built on **2026-12-27 13:44 UTC** from commit 66f8971 on branch main, for **openloops 0.1.330** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.1.330) is ahead of the latest release on PyPI (0.1.329): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 66f89715d014ea40f441bbb97fd97bdb068f82c0 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/openloops      |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/openloops                                                              |
| Run          | 52116789957                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | ce931a53c4b807f6712329dedae0ae1a1b3efddf (in the history of the built commit) |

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

Latest release: 0.1.329, older than the documented version (0.1.330).

## Reproduce

```bash
git clone https://github.com/addaix/openloops && cd openloops
git checkout 66f89715d014ea40f441bbb97fd97bdb068f82c0
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
