# Omokage

Omokage generates image tags and captions locally. The CLI and Vue workbench use the same model catalog, inference service and result stream.

```sh
python scripts/dev.py web-install
python scripts/dev.py web
python -m pip install -e '.[tags,captions]'
omokage models
omokage inspect image.png --model wd-vit-v3
omokage inspect image.png --model blip-large --prompt '' --params '{"numBeams":1}' --jsonl
omokage webui
```

Use `--debug` at any command level to write Omokage diagnostics to stderr. For example, `omokage models --debug --json` keeps stdout available for JSON. Pass `--data-dir PATH` at any level to override `OMOKAGE_DATA_DIR` for the invocation, including local management commands such as `omokage manage --local jobs list --data-dir ./dev-state`.

Use `--output-dir` to export dataset sidecars. Add `--review` to approve individual writes. The browser workbench can stream an inspection, queue a batch, review its images in a dataset and train a captioner from the reviewed annotations. The default bind address is local.

Use `omokage inspect --plan --model wd-vit-v3` to preview execution, `omokage readiness wd-vit-v3` to check availability and `omokage verify wd-vit-v3` to verify the downloaded weights. The workbench can retain an uploaded image for another model, generate candidates for selected dataset images and adopt a candidate after review. [Workflow details and measurements](docs/18-image-workflows.md) · [Incremental review and training validation](docs/19-incremental-review.md)

The workbench and documentation follow the primary system language reported by the browser. Chinese locales use Simplified Chinese, and other or unavailable locales use English. Each interface remembers a manual selection and can switch back to the system default. The CLI and developer commands follow the system locale. Set `OMOKAGE_LOCALE=zh-CN` or `OMOKAGE_LOCALE=en` to override it. API clients can select a response language with `Accept-Language`. The model's output language is controlled separately by `--language` or the workbench's output language setting.

The catalog includes the 25 lora-scripts workbench checkpoints and 11 sd-scripts profiles covering WD ONNX, TensorFlow SavedModel, optimized CL, original BLIP weights and GIT TextCaps. Select extras according to the backend: `tags`, `onnx-blocks`, `native`, `captions`, `sd-tags` or `savedmodel`. Torch-based inference and GPU ONNX Runtime need builds compatible with the target device. Set `OMOKAGE_MODEL_DIR` to use an existing model library and `OMOKAGE_DATA_DIR` to select the directory for run history and prepared ONNX graphs.

For models from sd-webui-wd14-tagger, see the [model ID mapping and inference comparison](docs/17-webui-tagger-models.md).

The workbench model library supports downloads, memory unloading and removal of installed weights. See the [runtime and model management guide](docs/08-runtime-and-model-management.md) for device selection, attention settings, memory recovery and CLI commands.

Detached jobs, remote inference, dataset review, training and the management CLI are documented in the [backend implementation and verification guide](docs/09-backend-parity.md).
Service hosting, remote agents, training experiments, memory policies and their verification are covered in the [backend completion guide](docs/10-backend-completion.md).

The [frontend implementation and verification guide](docs/11-frontend-completion.md) records the workbench and documentation changes. Task guides cover [batch results](site/content/docs/jobs-history.en.mdx), [dataset review and training](site/content/docs/datasets-training.en.mdx) and [model and device management](site/content/docs/management.en.mdx).
The [workbench completion plan and acceptance results](docs/12-workbench-parity.md) cover model readiness, editable history, live jobs, training controls and remote TLS.

The [CPU and CUDA inference benchmarks](docs/07-inference-performance.md) cover cold and warm latency, time to first text, and output comparisons for all model profiles.

The [implementation plan](docs/implementation-plan.md) records the source revisions. The [parity report](docs/06-implementation-results.md) lists the tested checkpoints, hardware measurements and the original BLIP CPU sampling difference. The application shell, visual components and documentation site adapt Mizuoto (GPL-3.0-only). The workbench interrogation behavior derives from lora-scripts (AGPLv3), with additional profiles based on sd-scripts (Apache-2.0). Weights retain their respective licenses.

## Development

Use Python 3.11 or newer, uv, Bun and Node.js with npm. From an active virtual environment:

```sh
uv pip install -e . --group dev
python scripts/dev.py web-install
python scripts/dev.py site-install
python scripts/dev.py dev
```

Open **http://127.0.0.1:5173** for the workbench. Vite proxies API requests to port **7870**. Both servers reload on source changes and stop together on Ctrl+C. To use separate run history and ports, run `python scripts/dev.py dev --data-dir ./dev-state --api-port 8780 --web-port 5174`. For CLI debugging, run `python scripts/dev.py debug inspect image.png --device cpu` and use the standard pdb commands.

Run `python scripts/dev.py <task>`. Run it without arguments to list every task.

| Task | Purpose |
| --- | --- |
| `dev`, `api-dev`, `web-dev` | Start the API and workbench together, or either one independently. For standalone Vite, set `OMOKAGE_BACKEND` to use a different API address. |
| `site-dev` | Serve the bilingual documentation at http://127.0.0.1:3000. |
| `check` | Run Ruff lint and formatting checks, ty, Python unit tests, workbench and site tests and TypeScript checks, and API type freshness. |
| `lint`, `format`, `typecheck-py` | Inspect Python code or apply Ruff's safe fixes and formatting. |
| `test-py`, `test-web`, `test-site` | Run one project's tests. Python accepts pytest arguments, e.g. `test-py -q tests/test_runtime.py`. |
| `openapi`, `typegen`, `typegen-check` | Print the OpenAPI JSON, regenerate the workbench types, or compare them with the current API. |
| `web`, `site` | Build the workbench into `omokage/webui/dist/` or the documentation into `site/.output/public/`. Set `VITE_BASE_PATH` for a site hosted under a prefix. |
| `wheels`, `smoke` | `wheels` builds the workbench, packages its compiled assets in the sdist, then builds the wheel from that sdist. Use `wheels --skip-web` to reuse `omokage/webui/dist/`. `smoke` installs the wheel in a fresh environment and exercises the CLI, CPU inference, HTTP API and workbench. Both tasks default to `dist/`. Use `wheels --out DIR` and `smoke --dist DIR` for another directory. |
| `model-manifests` | Export file sizes and SHA-256 at the catalogue's pinned revisions to `dist/model-manifests/`. For offline hashing of installed files use `model-manifests wd-vit-v3 --local --out DIR`. |

### Browser and engine tests

The browser suite runs a CPU ONNX tagger, restores a foreground result after reload, and follows a background result through favourites, dataset review and ZIP export. It also opens a token-protected deployment under a URL prefix at mobile width. Install its dependencies and build the workbench first:

```sh
uv pip install -e '.[onnx-blocks]' playwright
python -m playwright install chromium
python scripts/dev.py web
python scripts/dev.py test-e2e
```

Run `python scripts/dev.py test-py -q tests/tiny` for offline CPU inference tests. Pytest builds miniature checkpoints in its temporary directory for all eight built-in engine IDs. Taggers classify solid-color images, native WD ViT scores are compared with ONNX Runtime, and streamed captions are compared token by token with recorded reference output. The caption tests use the same native PyTorch runtime as the CLI and workbench. The native ViT test also runs under a 1 MiB weight budget. Optional runtime dependencies determine which cases run: use `-rs` to list skips. TensorFlow SavedModel cases can run separately with `-k savedmodel` in an environment with the SavedModel extra. These tests are included in the default Python suite.

Install `omokage[captions]` for BLIP, GIT, BLIP-2 and visual chat models. Omokage reads published weights and tokenizer files directly, runs the vision encoder in PyTorch, and streams tokens using a request-local KV cache. The [native caption migration report](docs/16-native-captions.md) lists the checkpoints and verification settings.

Use `test-engines` for real model weights. By default it runs all installed models with available dependencies. Pass model IDs or a family to select specific models. Set `OMOKAGE_MODEL_DIR` to reuse a model library. The suite runs an image through the streaming service, verifies the saved result and checks that caption deltas reconstruct the model text. Select a test image, device, backend or GPU weight budget with `OMOKAGE_TEST_IMAGE`, `OMOKAGE_TEST_DEVICE`, `OMOKAGE_TEST_BACKEND` and `OMOKAGE_TEST_WEIGHT_BUDGET_MB`.

```sh
OMOKAGE_TEST_DEVICE=cpu python scripts/dev.py test-engines wd-vit-v3 blip-large -- -q
OMOKAGE_TEST_IMAGE=photo.png OMOKAGE_TEST_DEVICE=cuda:0 python scripts/dev.py test-engines blip-large
```

For remote model residency, supervised training stages, measured GPU memory profiles, WebSocket clients and container deployment, see the [backend lifecycle guide](docs/13-backend-lifecycle.md).

For device budgets, reproducible training, dataset preparation, storage repair, TOML deployment settings and the local or remote management CLI, see the [backend operations guide](docs/14-backend-operations.md).

The [backend directory guide](docs/15-backend-layout.md) maps inference services, engine implementations, runtime policies, HTTP routes and CLI commands to their Python packages.
