"""Bundle the compiled Windows application, user guide, notices and checksums."""

import hashlib
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dist"
exe = OUT / "HueSyncBLE.exe"


def checksum(p):
    return hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name + "\r\n"


package = OUT / "HueSyncBLE-1.6.0.zip"
with ZipFile(package, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
    z.write(exe, exe.name)
    for name in ("README.txt", "LICENSES.txt"):
        data = (ROOT / name).read_text(encoding="utf-8-sig").replace("\n", "\r\n")
        z.writestr(name, data.encode("utf-8-sig" if name == "README.txt" else "utf-8"))
    z.writestr("SHA256.txt", checksum(exe))
with ZipFile(package) as z:
    if z.testzip():
        raise ValueError("Archive check failed")
(OUT / "SHA256SUMS.txt").write_bytes(checksum(package).encode("ascii"))
print(checksum(package))
