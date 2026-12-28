"""Minimal read/repack helpers for Unity AssetBundles holding TextAssets."""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.abspath(os.path.join(HERE, "..", "..", "vendor"))
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

import functools

if not hasattr(functools, "cache"):
    functools.cache = functools.lru_cache(maxsize=None)
import UnityPy


def read_raw_textasset(obj):
    raw = obj.get_raw_data()
    name_len = struct.unpack_from("<I", raw, 0)[0]
    name = raw[4:4 + name_len].decode("utf-8")
    pos = (4 + name_len + 3) & ~3
    size = struct.unpack_from("<I", raw, pos)[0]
    payload = raw[pos + 4:pos + 4 + size]
    if len(payload) != size:
        raise ValueError("short TextAsset payload for %r" % name)
    return name, payload


def _text_assets_from_env(env):
    return dict(read_raw_textasset(o) for o in env.objects if o.type.name == "TextAsset")


def text_assets(bundle_path):
    with open(bundle_path, "rb") as f:
        return text_assets_from_bytes(f.read())


def text_assets_from_bytes(bundle_data):
    return _text_assets_from_env(UnityPy.load(bundle_data))


def _rebuild_textasset_raw(raw, payload):
    name_len = struct.unpack_from("<I", raw, 0)[0]
    pos = (4 + name_len + 3) & ~3
    new_raw = raw[:pos] + struct.pack("<I", len(payload)) + payload
    while len(new_raw) % 4:
        new_raw += b"\0"
    return new_raw


def repack_textassets(source_bundle_path, replacements):
    """Return a rebuilt AssetBundle with selected TextAssets replaced by name.

    Untouched TextAssets keep their original serialized object bytes.
    """
    with open(source_bundle_path, "rb") as f:
        env = UnityPy.load(f.read())
    seen = set()
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        raw = obj.get_raw_data()
        name_len = struct.unpack_from("<I", raw, 0)[0]
        name = raw[4:4 + name_len].decode("utf-8")
        if name in replacements:
            obj.set_raw_data(_rebuild_textasset_raw(raw, replacements[name]))
            seen.add(name)
    missing = set(replacements) - seen
    if missing:
        raise ValueError("TextAsset(s) not found in bundle: %s" % sorted(missing))
    return bytes(env.file.save(packer="original"))
