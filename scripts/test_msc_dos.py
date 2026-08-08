#!/usr/bin/env python3
"""Generate, compile, and execute Csmith programs with Microsoft C 5.1."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_KVIKDOS = Path("/home/xor/kvikdos/kvikdos")
DEFAULT_MSC = Path("/home/xor/inertia_player/dos_compilers/Microsoft C v5")


def run(command: list[str], *, cwd: Path, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    """Run one command and retain output for deterministic failure reports."""
    try:
        return subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"command timed out after {timeout}s: {' '.join(command)}") from error


def require_success(result: subprocess.CompletedProcess[str], label: str) -> None:
    """Raise a useful error when one generation or DOS tool step fails."""
    if result.returncode == 0:
        return
    raise RuntimeError(
        f"{label} failed with exit {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


def copy_runtime(destination: Path, build_dir: Path) -> None:
    """Assemble the source and generated runtime headers in one DOS include tree."""
    for pattern in ("*.h", "*.H"):
        for source in (ROOT / "runtime").glob(pattern):
            shutil.copy2(source, destination / source.name)
    for source in (build_dir / "runtime").glob("safe_math*.h"):
        if source.name == "safe_math.h":
            shutil.copy2(source, destination / "SAFEMATH.H")


def dos_command(kvikdos: Path, work: Path, msc: Path, program: str, *args: str) -> list[str]:
    """Build a KvikDOS command with separate writable and compiler drives."""
    return [
        str(kvikdos),
        f"--mount=C:{work}/",
        f"--mount=D:{msc}/",
        "--drive=C",
        "--cwd-dos=C:\\",
        "--env=LIB=D:\\lib",
        "--env=INCLUDE=C:\\;D:\\inc",
        program,
        *args,
    ]


def test_seed(seed: int, csmith: Path, build_dir: Path, kvikdos: Path, msc: Path) -> str:
    """Require equal checksums from unoptimized and maximally optimized builds."""
    with tempfile.TemporaryDirectory(prefix=f"csmith-msc-{seed}-") as tmp:
        work = Path(tmp)
        copy_runtime(work, build_dir)
        generated = run([str(csmith), "--seed", str(seed), "--output", "TEST.C"], cwd=work)
        require_success(generated, f"seed {seed} generation")

        checksums: dict[str, str] = {}
        for name, option in (("OD", "/Od"), ("OX", "/Ox")):
            obj = f"T{name}.OBJ"
            exe = f"T{name}.EXE"
            compiled = run(
                dos_command(
                    kvikdos, work, msc, "D:\\CL.EXE", "/c", "/AS", option,
                    f"/Fo{obj}", "/I", "C:\\", "TEST.C",
                ),
                cwd=work,
            )
            require_success(compiled, f"seed {seed} Microsoft C {option} compilation")

            linked = run(
                dos_command(kvikdos, work, msc, "D:\\LINK.EXE", f"{obj},{exe},,,D:\\lib\\SLIBCE.LIB"),
                cwd=work,
            )
            require_success(linked, f"seed {seed} Microsoft LINK {option}")

            executed = run(dos_command(kvikdos, work, msc, f"C:\\{exe}"), cwd=work, timeout=60)
            require_success(executed, f"seed {seed} DOS execution {option}")
            lines = [line.strip() for line in executed.stdout.splitlines() if line.startswith("checksum = ")]
            if len(lines) != 1:
                raise RuntimeError(
                    f"seed {seed} {option} emitted {len(lines)} checksum lines: {executed.stdout!r}"
                )
            checksums[option] = lines[0]
        if len(set(checksums.values())) != 1:
            raise RuntimeError(f"seed {seed} optimization checksum mismatch: {checksums}")
        return checksums["/Od"]


def main() -> int:
    """Run the requested deterministic seed set through the DOS compiler lane."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", default="1,2,3")
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build")
    parser.add_argument("--kvikdos", type=Path, default=Path(os.environ.get("KVIKDOS", DEFAULT_KVIKDOS)))
    parser.add_argument("--msc", type=Path, default=Path(os.environ.get("MSC5_ROOT", DEFAULT_MSC)))
    args = parser.parse_args()
    csmith = args.build_dir / "src/csmith"
    for required in (csmith, args.kvikdos, args.msc / "CL.EXE", args.msc / "LINK.EXE"):
        if not required.exists():
            parser.error(f"required path does not exist: {required}")

    seeds = [int(value) for value in args.seeds.split(",") if value]
    for seed in seeds:
        checksum = test_seed(seed, csmith, args.build_dir, args.kvikdos, args.msc)
        print(f"seed={seed} {checksum}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
