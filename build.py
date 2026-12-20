"""Validate the public sources and build a bounded, data-only vector catalog."""

import hashlib
import io
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SVG = "{http://www.w3.org/2000/svg}"
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+")
TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
ARITY = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7, Z=0)
REQUIRED = {"television", "timer", "play", "security_camera", "video_camera"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def validate_path(data):
    check(0 < len(data) <= 16384 and data.startswith(("M", "m")), "Invalid move")
    check(not TOKEN.sub("", data).strip(" ,\t\n"), "Unsupported path command")
    tokens = TOKEN.findall(data)
    index = 0
    while index < len(tokens):
        command = tokens[index].upper()
        check(command in ARITY, "Expected a path command")
        index += 1
        start = index
        while index < len(tokens) and not tokens[index].isalpha():
            value = float(tokens[index])
            check(abs(value) <= 16384, "Coordinate out of bounds")
            if command == "A":
                if (index - start) % 7 in (3, 4):
                    check(value in (0, 1), "Invalid arc flag")
                if (index - start) % 7 in (0, 1):
                    check(value > 0, "Invalid arc radius")
            index += 1
        count, arity = index - start, ARITY[command]
        check((count > 0 and count % arity == 0) if arity else count == 0, "Invalid path arguments")


def vector(file):
    check(file.is_file() and not file.is_symlink() and file.stat().st_size <= 65536, f"Invalid {file}")
    source = file.read_text(encoding="utf-8")
    check("<!" not in source and "<?" not in source, "SVG declarations are not allowed")
    svg = ET.fromstring(source)
    check(svg.tag == SVG + "svg" and set(svg.attrib) == {"viewBox"}, "Use only viewBox on svg")
    x, y, width, height = map(float, svg.attrib["viewBox"].split())
    check(x == y == 0 and 1 <= width <= 4096 and 1 <= height <= 4096, "Invalid viewBox")
    check(1 <= len(svg) <= 32 and not (svg.text or "").strip(), "Invalid SVG content")
    paths = []
    for path in svg:
        check(path.tag == SVG + "path" and len(path) == 0 and
              not ((path.text or "") + (path.tail or "")).strip() and
              set(path.attrib) <= {"fill", "fill-rule", "d"}, "Only simple filled paths are allowed")
        fill = path.get("fill", "")
        check(re.fullmatch(r"#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?", fill), "Invalid fill")
        rule = path.get("fill-rule", "nonzero")
        check(rule in ("nonzero", "evenodd"), "Invalid fill rule")
        data = path.get("d", "").strip()
        validate_path(data)
        # Android stores the alpha channel first. SVG stores it last.
        paths.append({"argb": (fill[7:] or "ff") + fill[1:7], "evenOdd": rule == "evenodd", "d": data})
    return {"width": width, "height": height, "paths": paths}


def compile_icons(records, directory):
    check(type(records) is list and 1 <= len(records) <= 512, "Invalid icon count")
    names, packages, files = set(), set(), set()
    result = []
    for record in records:
        check(set(record) <= {"name", "packages", "scale", "tint", "neutral", "badge"}, "Unknown icon property")
        name, ids = record["name"], record["packages"]
        check(NAME.fullmatch(name) and name not in names, f"Invalid or duplicate name {name}")
        names.add(name)
        check(type(ids) is list and len(ids) <= 64 and (ids or name in REQUIRED), "Invalid package list")
        for package in ids:
            check(len(package) <= 255 and PACKAGE.fullmatch(package) and package not in packages,
                  f"Invalid or duplicate package {package}")
            packages.add(package)
        scale = record.get("scale", 1)
        check(type(scale) in (float, int) and math.isfinite(scale) and .5 <= scale <= 1.6, "Invalid scale")
        if "tint" in record:
            check(re.fullmatch(r"foreground|#[a-fA-F0-9]{6}", record["tint"]), "Invalid tint")
        if "badge" in record:
            badge = record["badge"]
            check(type(badge) is list and len(badge) == 2 and
                  all(type(coord) is int and 10 <= coord <= 70 for coord in badge), "Invalid badge position")
        icon = dict(record)
        for key in ("vector", "neutral"):
            if key == "neutral" and key not in record:
                continue
            stem = name if key == "vector" else record[key]
            check(NAME.fullmatch(stem) and stem not in files, "Invalid or duplicate SVG")
            files.add(stem)
            icon[key] = vector(directory / (stem + ".svg"))
        if "neutral" in icon:
            check(all(icon["vector"][k] == icon["neutral"][k] for k in ("width", "height")),
                  "Color and neutral views must match")
        result.append(icon)
    check(REQUIRED <= names, "Missing a reserved launcher icon")
    check({f.name for f in directory.iterdir()} == {s + ".svg" for s in files}, "Unreferenced file")
    return result


def build(root):
    catalog = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
    version = catalog["version"]
    check(set(catalog) == {"version", "icons"} and type(version) is int and 1 <= version <= 2100000000,
          "Invalid version")
    icons = compile_icons(catalog["icons"], root / "icons")
    notices = [(root / f).read_text(encoding="utf-8") for f in ("SOURCES.md", "Phosphor-LICENSE.txt")]
    data = json.dumps(dict(schema=1, version=version, icons=icons, notices=notices),
                      sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    check(len(data) <= 1048576, "Catalog exceeds 1 MiB")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        entry = zipfile.ZipInfo("catalog.json")
        entry.create_system = 3
        archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    blob = buf.getvalue()
    check(len(blob) <= 524288, "Archive exceeds 512 KiB")
    return version, blob


if __name__ == "__main__":
    revision, bundle = build(Path(__file__).parent)
    Path("dist").mkdir(exist_ok=True)
    Path("dist/icons.zip").write_bytes(bundle)
    print(f"v{revision}, {len(bundle)} bytes, SHA-256 {hashlib.sha256(bundle).hexdigest()}")
