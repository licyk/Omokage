"""Generate the Vue client types, check their freshness or print the OpenAPI schema."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "omokage/webui"
TYPES = WEB / "src/api/schema.d.ts"
sys.path.insert(0, str(ROOT))


def main():
    from omokage.api.app import create_app
    from omokage.core.i18n import tr

    parser = argparse.ArgumentParser(description=tr(__doc__ or ""))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--print", action="store_true", dest="print_schema")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        schema = json.dumps(create_app(workspace).openapi(), indent=2)
        if args.print_schema:
            print(schema)
            return 0
        source = workspace / "openapi.json"
        source.write_text(schema, encoding="utf-8")
        generated = workspace / "schema.d.ts"
        status = subprocess.run(["node", "node_modules/openapi-typescript/bin/cli.js", source, "-o", generated], cwd=WEB).returncode
        if status:
            return status
        content = generated.read_text(encoding="utf-8")
        if args.check:
            if not TYPES.exists() or TYPES.read_text(encoding="utf-8") != content:
                print(tr("Stale API types. Run python scripts/dev.py typegen."), file=sys.stderr)
                return 1
        else:
            TYPES.write_text(content, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
