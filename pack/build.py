import hashlib
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

pack = Path(__file__).resolve().parent
src = pack.parent
root = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.parent.mkdir(parents=True, exist_ok=True)
os.chdir(pack)
rsrc = Path(
    os.environ.get("GOBIN")
    or (Path(subprocess.check_output(["go", "env", "GOPATH"], text=True).strip()) / "bin")
) / ("rsrc.exe" if os.name == "nt" else "rsrc")
if (src / "engine" / "target.json").exists():
    raise ValueError("Do not include private device profiles")
with ZipFile("payload.zip", "w", ZIP_DEFLATED, compresslevel=6) as z:
    for d in (root / "runtime", src / "engine", src / "assets"):
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.suffix not in (".pyc", ".lib", ".exp") and "__pycache__" not in p.parts:
                z.write(p, p.relative_to(d.parent))
    for p in sorted(src.glob("*.py")):
        z.write(p, p.name)
    for p in [
        src / "README.txt",
        src / "LICENSES.txt",
        pack / "GPL-3",
        pack / "LGPL-3",
        pack / "GO-LICENSE.txt",
    ]:
        if p.name == "README.txt":
            z.writestr(
                p.name, p.read_text(encoding="utf-8-sig").replace("\n", "\r\n").encode("utf-8-sig")
            )
        else:
            z.write(p, p.name)
with ZipFile("payload.zip") as z:
    assert not z.testzip()
    assert z.read("runtime/pythonw.exe")[:2] == b"MZ"
    assert len(z.namelist()) == len(set(n.casefold() for n in z.namelist()))
    print(len(z.namelist()), "files")
subprocess.run(
    [
        str(rsrc),
        "-arch",
        "amd64",
        "-ico",
        "../assets/Icon.ico",
        "-manifest",
        "app.manifest",
        "-o",
        "rsrc_windows_amd64.syso",
    ],
    check=True,
)
subprocess.run(
    ["go", "build", "-buildvcs=false", "-trimpath", "-ldflags=-s -w -H=windowsgui", "-o", str(out), "."],
    check=True,
    env={**os.environ, "GOOS": "windows", "GOARCH": "amd64", "CGO_ENABLED": "0"},
)
print(out, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())
