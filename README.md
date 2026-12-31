<div align="center">

# Omokage

<p align="center">
  <a href="https://github.com/licyk/Omokage/stargazers">
    <img src="https://img.shields.io/github/stars/licyk/Omokage?style=flat&logo=github&logoColor=silver&color=bluegreen&labelColor=grey" alt="Stars">
  </a>
  <a href="https://github.com/licyk/Omokage/issues">
    <img src="https://img.shields.io/github/issues/licyk/Omokage?style=flat&logo=github&logoColor=silver&color=bluegreen&labelColor=grey" alt="Issues">
  </a>
  <a href="https://github.com/licyk/Omokage/commits/main">
    <img src="https://flat.badgen.net/github/last-commit/licyk/Omokage/main?icon=github&color=green&label=last%20main%20commit" alt="Last main commit">
  </a>
  <a href="https://github.com/licyk/Omokage/actions/workflows/ci.yml">
    <img src="https://github.com/licyk/Omokage/actions/workflows/ci.yml/badge.svg" alt="CI">
  </a>
  <a href="https://github.com/licyk/Omokage/actions/workflows/release.yml">
    <img src="https://github.com/licyk/Omokage/actions/workflows/release.yml/badge.svg" alt="Release">
  </a>
  <a href="https://pypi.org/project/omokage/">
    <img src="https://img.shields.io/pypi/v/omokage?style=flat&logo=pypi&logoColor=silver&color=bluegreen&labelColor=grey" alt="PyPI version">
  </a>
  <a href="https://pypi.org/project/omokage/">
    <img src="https://img.shields.io/pypi/pyversions/omokage?style=flat&logo=python&logoColor=silver&color=bluegreen&labelColor=grey" alt="Python versions">
  </a>
  <a href="https://github.com/licyk/Omokage/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/licence-AGPL--3.0--only-bluegreen?style=flat&labelColor=grey" alt="Licence: AGPL-3.0-only">
  </a>
</p>

**English** · [简体中文](https://github.com/licyk/Omokage/blob/main/README.zh-CN.md)

</div>

Tag and caption images on your own machine: WD taggers, BLIP, GIT, BLIP-2, visual chat models and the
sd-scripts checkpoints, behind one web UI, one command line and one HTTP API. Interrogate one image or a
whole folder, review what came back, write it beside the image as a caption file, and train a captioner on
what you approved.

Every model runs through the same catalog, inference service and result stream, so a request and its
results look the same whichever engine answers them. Weights are downloaded on demand and kept in one
library; GPU memory is managed for all of them together, and a model that does not fit loads in parts.

- **Website:** <https://omokage.netlify.app>
- **Documentation:** <https://omokage.netlify.app/docs/> (English and Chinese; its sources are in `site/`, and
  `python scripts/dev.py site-dev` serves them locally)

## Features

- **Interrogate** with any installed model: tags with per-category thresholds, or a caption from a prompt.
  One image, a selection, a pasted image or a folder on the server.
- **Work through a folder**: depth first or its own images only, with the caption written beside each image —
  overwritten, kept, filled where missing, or with the new tags before or after what is there.
- **Follow a run as it happens**: progress and each result arrive while the model works, and several runs
  queue behind one another. History keeps every run, its parameters and its outputs.
- **Review before you train**: a dataset of samples with captions, reviewed one by one, with candidate
  captions generated for the ones still unlabelled and adopted after a look.
- **Train a captioner** on what you reviewed, with the same options the run uses, then register the result
  as a model the workbench can use.
- **Manage models and engines**: download, import from a folder of weights, verify, remove; choose the device,
  dtype, attention and weight placement per engine.
- **Store and serve**: runs, presets, datasets and models live in a persistent data folder, and the API and
  the workbench can be exposed with a prefix, an access token and TLS.

## Install

You need Python 3.11 or newer. The workbench is served by the API, so one install is enough.

**From PyPI:**

```bash
pip install omokage                 # the API, the CLI and the workbench
pip install "omokage[tags]"         # plus ONNX Runtime, for the WD taggers
pip install "omokage[captions]"     # plus torch, for BLIP, GIT, BLIP-2 and visual chat models
omokage webui                       # http://127.0.0.1:7870
```

**From a source checkout:**

```bash
git clone https://github.com/licyk/Omokage.git && cd Omokage
uv venv .venv --python 3.11
uv pip install --python .venv/bin/python -e ".[tags,captions]"
python scripts/dev.py web-install && python scripts/dev.py web   # build the UI once (needs bun)
.venv/bin/omokage webui
```

**With Docker** (models and data go to the `/data` volume):

```bash
docker build -t omokage .
docker run -p 7870:7870 -v omokage-data:/data omokage
```

## Quick start

The workbench opens on **Interrogate**. A model downloads when it is first used, so the button turns into
its download; Settings › Model chooses another. The same from the command line:

```bash
omokage models                                                    # what the catalog holds, and what is installed
omokage inspect image.png --model wd-vit-v3                       # tags
omokage inspect image.png --model blip-large --prompt ''          # a caption
omokage inspect photos/ --model wd-vit-v3 --save overwrite        # a folder, each caption beside its image
omokage inspect image.png --model wd-vit-v3 --jsonl               # one JSON event per line, as it goes
```

`omokage inspect --plan --model wd-vit-v3` previews what would run; `omokage readiness wd-vit-v3` says
whether the weights are there; `omokage verify wd-vit-v3` checks them against the catalog. `--debug` at any
level writes diagnostics to stderr, and `--data-dir PATH` overrides the data folder for one invocation.

## Extras

Models arrive in several formats, and each needs its own optional dependency. Install the one your models
use, or several:

| Extra | For |
| --- | --- |
| `tags` | ONNX taggers (WD ViT, SwinV2, ConvNeXt and MOAT) |
| `onnx-blocks` | ONNX weights read and run in parts, for a GPU smaller than the model |
| `captions` | torch models: BLIP, GIT, BLIP-2, SmolVLM2, Qwen-VL, LLaVA, JoyCaption |
| `native` | the same torch models loaded through the native runtime |
| `sd-tags` | the sd-scripts ONNX tagger profiles |
| `savedmodel` | the sd-scripts TensorFlow SavedModel profiles |

All of them are listed with their sizes in the workbench's model tab, and `omokage models --json` reports
which are installed.

## Configuration

| Variable | What it sets |
| --- | --- |
| `OMOKAGE_DATA_DIR` | Runs, presets, datasets, model settings and trained models |
| `OMOKAGE_MODEL_DIR` | An existing model library, instead of the one in the data folder |
| `OMOKAGE_LOCALE` | The interface language: `zh-CN` or `en` |
| `OMOKAGE_ACCESS_TOKEN` | A token every request must carry |
| `OMOKAGE_ALLOWED_HOSTS` | Extra host names the server answers to |

The interface follows the language the browser reports; Chinese locales get Simplified Chinese and the rest
English, and a manual choice is remembered. API clients can ask for either with `Accept-Language`. The model's
own output language is a model setting, chosen separately.

## Documentation

- [Quick start](https://omokage.netlify.app/docs/quick-start)
- [Installation](https://omokage.netlify.app/docs/installation)
- [Image inspection](https://omokage.netlify.app/docs/guide-inspect)
- [Models](https://omokage.netlify.app/docs/guide-models)
- [History](https://omokage.netlify.app/docs/guide-history)
- [Datasets and training](https://omokage.netlify.app/docs/guide-datasets)
- [Command line](https://omokage.netlify.app/docs/cli)
- [Engine reference](https://omokage.netlify.app/docs/engines)
- [Docker](https://omokage.netlify.app/docs/advanced-docker)

## Development

```bash
python scripts/dev.py dev          # the API and the workbench, reloading as they change
python scripts/dev.py check        # lint, types, the Python and web suites, and the API types
python scripts/dev.py test-e2e     # the built workbench in a real browser
```

## Licence

Omokage is licensed under the GNU Affero General Public License v3.0 only
([LICENSE](https://github.com/licyk/Omokage/blob/main/LICENSE)). The
interrogation behaviour derives from lora-scripts (AGPLv3), with additional profiles based on sd-scripts
(Apache-2.0); the application shell, its components and the documentation site adapt Mizuoto (GPL-3.0-only).
The third-party components and their terms are listed in
[NOTICE](https://github.com/licyk/Omokage/blob/main/NOTICE).
Model weights keep their own licences, listed in the workbench and in
`omokage models --json`.
[NOTICE](https://github.com/licyk/Omokage/blob/main/NOTICE).

### Embedded image collections

An embedding integration can opt in to restricted instance-image views by constructing
`OmokageServer(..., token=global_token, collection_views=True)`. The embedding
application owns the instance identity and current output-directory set:

```python
from omokage.embed import CollectionGroup, OmokageServer

server = OmokageServer(data_dir, token=global_token, collection_views=True)
server.replace_collections([CollectionGroup(instance_key, instance_identity, name, tuple(output_roots))])
server.start()
ticket = server.issue_collection_view(instance_key, instance_identity)
# Open /#/inspect?collection=1&collection_ticket=<URL-encoded ticket>.
```

The global workbench still opens independently with its global access token.
Collection tickets are one-use (60 seconds), redeemed for view-only sessions
(10 minutes idle), and never authorize the global API, arbitrary local paths,
or Socket.IO. Call `pause_collections()` as soon as the embedding application's
authoritative tracking state becomes uncertain, then `replace_collections()`
with the current verified snapshot. Changing the instance identity or roots
revokes old views and cancels associated jobs. Closing the server revokes all.

Collection browsing is paginated, with opaque image IDs and snapshot-bound
cursors. Selection across pages remains exact; selecting all covers the full
snapshot, regardless of filter. Images are checked again before reading and
writing. By default run results do not write files; sidecar writes require
explicit selection. The same scheduler and models power both workbenches.
