"""Record first text, final tokens and CUDA memory for the requested weight budgets."""

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omokage.core.i18n import tr
from scripts.parity import DEFAULT_ROOT


def measure(args):
    import torch

    from omokage.core.inference.request import Options
    from omokage.core.inference.service import Input, InspectService

    report = []
    for value in args.budgets:
        budget = None if value == "resident" else int(value)
        gc.collect()
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        opts = Options(
            model=args.model,
            device="cuda",
            dtype=args.dtype,
            raw=True,
            weight_budget_mb=budget,
            prompt=args.prompt,
            params={"numBeams": 1, "maxNewTokens": args.steps},
        )
        with TemporaryDirectory() as data:
            service = InspectService(Path(data))
            run = service.create(opts, [Input(args.image.name, args.image)])
            events = []
            start = time.perf_counter()
            for event in service.events(run):
                events.append((event, time.perf_counter() - start))
            if events[-1][0]["status"] != "completed":
                raise RuntimeError([e["message"] for e, _ in events if "message" in e])
            result, elapsed = next((e, t) for e, t in events if e["type"] == "item.result")
            first = next((t for e, t in events if e["type"] == "text.delta"), None)
            report.append(
                dict(
                    budget_mib=budget,
                    revision=result["revision"],
                    text=result["text"],
                    tokens=result["token_ids"],
                    resident_bytes=result["resident_weight_bytes"],
                    transferred_bytes=result["transferred_weight_bytes"],
                    peak=torch.cuda.max_memory_allocated(),
                    first_delta_seconds=first,
                    result_seconds=elapsed,
                    image=str(args.image.resolve()),
                    matches_first=result["token_ids"] == report[0]["tokens"] if report else True,
                    device=torch.cuda.get_device_name(),
                    dtype=args.dtype,
                )
            )
            del service
        output = args.root / "reports" / f"{args.model}-service-placement.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    parser.add_argument("model")
    parser.add_argument("budgets", nargs="+", help=tr("resident or a weight budget in MiB"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--image", type=Path, default=Path.home() / "code_workspace/images/banner.jpg")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--dtype", default="float16")
    parser.add_argument("--steps", type=int, default=16)
    args = parser.parse_args()
    os.environ.setdefault("OMOKAGE_MODEL_DIR", str(args.root / "models"))
    measure(args)
