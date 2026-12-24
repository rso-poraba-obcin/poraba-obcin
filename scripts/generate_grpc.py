"""Generate the Python code of the gRPC contracts next to their .proto files.

uv run python scripts/generate_grpc.py            # after changing a .proto file
uv run python scripts/generate_grpc.py --check    # in CI: fails if the code is out of date
"""

from __future__ import annotations

import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from grpc_tools import protoc

SRC = Path(__file__).resolve().parents[1] / "libs" / "common" / "src"


def generate(out: Path) -> list[Path]:
    """Write the code below `out` and return the paths, relative to it."""
    protos = sorted((SRC / "poraba_common" / "rpc").glob("*.proto"))
    args = ["", f"-I{SRC}", f"-I{files('grpc_tools') / '_proto'}"]
    args += [f"--python_out={out}", f"--pyi_out={out}", f"--grpc_python_out={out}"]
    if protoc.main([*args, *map(str, protos)]) != 0:
        sys.exit("protoc failed")
    return [
        proto.relative_to(SRC).with_name(proto.stem + ending)
        for proto in protos
        for ending in ("_pb2.py", "_pb2.pyi", "_pb2_grpc.py")
    ]


def main() -> None:
    if "--check" not in sys.argv[1:]:
        for path in generate(SRC):
            print(path.as_posix())
        return
    with tempfile.TemporaryDirectory() as tmp:
        old = [
            path.name
            for path in generate(Path(tmp))
            if not (SRC / path).exists()
            or (SRC / path).read_text(encoding="utf-8")
            != (Path(tmp) / path).read_text(encoding="utf-8")
        ]
    if old:
        sys.exit(f"out of date: {', '.join(old)}. Run scripts/generate_grpc.py")
    print("The gRPC code is up to date")


if __name__ == "__main__":
    main()
