"""Offline release metadata, notices, archive validation and ZIP creation."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import platform
import shutil
import ssl
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INFO = json.loads((ROOT / "release.json").read_text(encoding="utf-8"))


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(require_public=False):
    if require_public and (not INFO["author"] or not INFO["contact_url"]):
        raise RuntimeError("作者名・連絡先をrelease.jsonに設定してから公開版を作成してください。")
    if INFO["contact_url"] and not INFO["contact_url"].startswith(("https://", "mailto:")):
        raise RuntimeError("連絡先にはHTTPS URLまたはmailto:を設定してください。")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    version = tuple(map(int, INFO["file_version"].split(".")))
    strings = {"FileDescription": INFO["name"], "ProductName": INFO["name"],
               "FileVersion": INFO["file_version"], "ProductVersion": INFO["version"],
               "CompanyName": INFO["author"] or "Unspecified", "LegalCopyright": INFO["copyright"],
               "OriginalFilename": "EasyRename.exe"}
    pairs = ",\n".join(f"StringStruct({key!r}, {value!r})" for key, value in strings.items())
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f,
                   flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('041104B0', [{pairs}])]),
        VarFileInfo([VarStruct('Translation', [1041, 1200])])])
"""
    (build / "version_info.txt").write_text(text, encoding="utf-8")
    deps = {d.metadata["Name"]: d.version for d in metadata.distributions()}
    environment = {"python": sys.version, "openssl": ssl.OPENSSL_VERSION,
                   "platform": platform.platform(), "packages": dict(sorted(deps.items()))}
    (ROOT / "DEPENDENCIES.json").write_text(json.dumps(environment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    notices = ["EasyRename third-party notices\nFull upstream license texts follow.\n"
               "Build tools are also listed for traceability; this does not imply they are all bundled.\n"]
    for dist in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
        found = []
        for path in dist.files or []:
            if path.name.lower().startswith(("license", "copying", "notice", "authors")) and ".dist-info/" in str(path).replace("\\", "/"):
                found.append(path)
        if not found:
            raise RuntimeError(f"License text missing: {dist.metadata['Name']}")
        for path in found:
            notices.append(f"\n{'=' * 72}\n{dist.metadata['Name']} {dist.version} — {path.name}\n{'=' * 72}\n"
                           + Path(dist.locate_file(path)).read_text(encoding="utf-8", errors="replace"))
    runtime = Path(sys.base_prefix)
    notices.append("\n=== Python runtime LICENSE.txt ===\n" + (runtime / "LICENSE.txt").read_text(encoding="utf-8"))
    sources = ROOT / "licenses" / "runtime"
    for item in json.loads((sources / "SOURCES.json").read_text(encoding="utf-8")):
        if sha256(sources / item["file"]) != item["sha256"]:
            raise RuntimeError(f"Runtime license hash mismatch: {item['file']}")
    for path in sorted(sources.glob("*.txt")):
        notices.append(f"\n=== {path.name} ===\n" + path.read_text(encoding="utf-8"))
    required = {"Python-third-party.txt", "Tcl.txt", "Tk.txt", "tkdnd.txt", "OpenSSL.txt"}
    if not required.issubset({p.name for p in sources.glob("*.txt")}):
        raise RuntimeError("Runtime license texts are incomplete; see licenses/runtime.")
    (ROOT / "THIRD_PARTY_LICENSES.txt").write_text("\n".join(notices), encoding="utf-8")


def inspect_archive(exe):
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(exe))
    entries = sorted(archive.toc)
    if "translate.html" not in entries:
        raise RuntimeError("Translation page missing")
    tkdnd = [name for name in entries if "tkinterdnd2/tkdnd/" in name.replace("\\", "/")]
    if not tkdnd or any("/win-x64/" not in name.replace("\\", "/") for name in tkdnd):
        raise RuntimeError("Incorrect tkdnd platform data")
    if not any(name.endswith("libtkdnd2.10.3.dll") for name in tkdnd):
        raise RuntimeError("Windows tkdnd DLL missing")
    if any("1_1" in name.lower() and ("ssl" in name.lower() or "crypto" in name.lower()) for name in entries):
        raise RuntimeError("Legacy OpenSSL 1.1 DLL found")
    if not any("libssl-3" in name for name in entries):
        raise RuntimeError("OpenSSL 3 DLL missing")
    return {"entry_count": len(entries), "tkdnd": tkdnd,
            "tls": [name for name in entries if "libssl" in name or "libcrypto" in name],
            "python": [name for name in entries if name.startswith("python") and name.endswith(".dll")]}


def package(stage):
    stage = Path(stage).resolve()
    if not stage.is_relative_to(ROOT / "build"):
        raise RuntimeError("Staging directory must be under this project's build directory")
    exe = stage / "EasyRename.exe"
    inspection = inspect_archive(exe)
    (stage / "ARCHIVE_CHECK.json").write_text(json.dumps(inspection, indent=2), encoding="utf-8")
    documents = {"README.md": "README.txt", "LICENSE.txt": "LICENSE.txt",
                 "THIRD_PARTY_LICENSES.txt": "THIRD_PARTY_LICENSES.txt", "CHANGELOG.txt": "CHANGELOG.txt",
                 "DEPENDENCIES.json": "DEPENDENCIES.json", "仕様書.md": "仕様書.md",
                 "RELEASE_STATUS.md": "RELEASE_STATUS.md"}
    for source, target in documents.items():
        shutil.copy2(ROOT / source, stage / target)
    files = ["EasyRename.exe", *documents.values(), "ARCHIVE_CHECK.json"]
    (stage / "samples").mkdir(exist_ok=True)
    for sample in ("Summer vacation.txt", "Family photo.txt"):
        name = "samples/" + sample
        (stage / name).write_text("EasyRename sample. Safe to rename.\n", encoding="utf-8")
        files.append(name)
    (stage / "SHA256SUMS.txt").write_text("".join(f"{sha256(stage / name)}  {name}\n" for name in files), encoding="utf-8")
    label = "" if INFO["author"] and INFO["contact_url"] else "-review"
    zipname = f"EasyRename-v{INFO['version']}{label}.zip"
    with zipfile.ZipFile(stage / zipname, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in [*files, "SHA256SUMS.txt"]:
            archive.write(stage / name, name)
    with zipfile.ZipFile(stage / zipname) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("ZIP CRC verification failed")
        for name in files:
            if hashlib.sha256(archive.read(name)).hexdigest() != sha256(stage / name):
                raise RuntimeError(f"ZIP content hash mismatch: {name}")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    (dist / "samples").mkdir(exist_ok=True)
    for name in [*files, "SHA256SUMS.txt", zipname]:
        shutil.copy2(stage / name, dist / name)
    (dist / f"{zipname}.sha256").write_text(f"{sha256(dist / zipname)}  {zipname}\n", encoding="utf-8")
    print(json.dumps({"zip": str(dist / zipname), "sha256": sha256(dist / zipname),
                      "exe_size": exe.stat().st_size, "inspection": inspection}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("prepare", "package"))
    parser.add_argument("--require-public", action="store_true")
    parser.add_argument("--stage", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.require_public)
    else:
        if args.stage is None:
            parser.error("package requires --stage")
        package(args.stage)
