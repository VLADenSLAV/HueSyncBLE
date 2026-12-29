"""Build the portable runtime from upstream embeddable Python and pinned Windows wheels."""

import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CPYTHON = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def check(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")


def prepare(src, wheels, root):
    check(src, CPYTHON)
    entries = (HERE / "wheels.sha256").read_text().splitlines()
    for entry in entries:
        digest, name = entry.split()
        check(wheels / name, digest)
    runtime = root / "runtime"
    runtime.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(src) as z:
        z.extractall(runtime)
    shutil.copyfile(HERE / "LICENSE-PyWinRT.txt", runtime / "LICENSE-PyWinRT.txt")
    (runtime / "COMPONENTS.txt").write_text(
        "Hue Sync BLE | Windows x64\nhttps://www.python.org/downloads/release/python-31411/\n"
        "Embedded CPython with extra search paths in python314._pth. Packages from PyPI.\n"
        "Licenses in LICENSE.txt, LICENSE-PyWinRT.txt and packages/*.dist-info.\n"
        "SHA-256 of upstream archives\n" + CPYTHON + "  " + src.name + "\n" + "\n".join(entries) + "\n",
        encoding="utf-8",
    )
    for entry in entries:
        wheel = wheels / entry.split()[1]
        with zipfile.ZipFile(wheel) as z:
            for item in z.namelist():
                if item.endswith("/"):
                    continue
                if item.startswith("PySide6/"):
                    f = item[8:]
                    if f.startswith("Qt") and f not in {
                        f"Qt{v}{m}.{ext}"
                        for v, ext in [("6", "dll"), ("", "pyd")]
                        for m in ("Core", "Gui", "Widgets", "Svg")
                    }:
                        continue
                    if f.startswith("plugins/") and not f.startswith(
                        ("plugins/platforms/", "plugins/imageformats/qico", "plugins/imageformats/qsvg")
                    ):
                        continue
                    if f.startswith(
                        (
                            "examples/",
                            "translations/",
                            "qml/",
                            "include/",
                            "resources/",
                            "scripts/",
                            "glue/",
                            "typesystems/",
                            "metatypes/",
                            "doc/",
                            "opengl32sw",
                            "pyside6qml",
                        )
                    ) or f.endswith((".exe", ".pyi")):
                        continue
                if item.endswith((".exp", ".lib")) or "/tests/" in item or "/test/" in item:
                    continue
                dst = root / "runtime/packages" / item
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(z.read(item))
    (root / "runtime/python314._pth").write_bytes(
        b"python314.zip\r\n.\r\npackages\r\n..\r\n../engine\r\n"
    )
    print(root, sum(p.stat().st_size for p in root.rglob("*") if p.is_file()))


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
