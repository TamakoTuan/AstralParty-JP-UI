"""Resolve the stable CN cache locations for the verified two-file payload.

This does not parse catalogs, so a small version update that keeps the same
bundle directory names keeps working. If the bundle hash/name changes, the
installer refuses to guess and the payload must be rebuilt.
"""
import os
import re
import subprocess
import json

from . import addressables

# Verified against the current CN downloaded catalog (3.3.0 / 2026-12).
KNOWN_TARGETS = {
    "gamedata": {
        "bundle_name": "be8a6f7fa87357b26096b5a0ada25e0b",
        "bundle_hash": "c93e0fa9c3853eb790aaf14223731604",
        "filename": "GameData_CN_jp.bundle",
    },
    "langslot": {
        "bundle_name": "d708472a611c14032aa4d70e96daa433",
        "bundle_hash": "86b16395c1f06d5bff7463e8e685ed13",
        "filename": "Simplified_Chinese_slot_jp.bundle",
    },
}


def _find_cn_branch(game_dir):
    for entry in os.scandir(game_dir):
        if entry.is_dir() and os.path.isdir(os.path.join(entry.path, "AstralParty_CN_Data", "il2cpp_data")):
            return entry.path
    raise RuntimeError("未找到国服分支目录。")


def resolve_targets(game_dir):
    game_dir = addressables.find_game_dir(game_dir)
    branch = _find_cn_branch(game_dir)
    data = os.path.join(branch, "AstralParty_CN_Data")
    cache_roots = [
        os.path.join(data, "com.unity.addressables", "AssetBundles"),
        os.path.join(
            os.environ.get("USERPROFILE", os.path.expanduser("~")),
            "AppData", "LocalLow", "feimo", "AstralParty_CN", "com.unity.addressables", "AssetBundles"),
    ]
    out = {}
    for kind, info in KNOWN_TARGETS.items():
        candidates = [
            os.path.join(root, info["bundle_name"], info["bundle_hash"], "__data")
            for root in cache_roots
        ]
        target = next((p for p in candidates if os.path.isfile(p)), None)
        if target is None:
            raise RuntimeError(
                "未找到国服资源包 %s。游戏版本可能已更换资源包，"
                "需要重新生成补丁。" % info["bundle_name"])
        out[kind] = {"path": target, "info": info, "branch": branch, "game_dir": game_dir}
    return out


def launch_cn(game_dir, branch):
    addressables.launch_cn(game_dir)


def rebuild_payload(targets, output_dir):
    """Recreate the two verified-format bundles from current CN + INT files."""
    from . import patcher
    int_branch = None
    for entry in os.scandir(targets["gamedata"]["game_dir"]):
        if entry.is_dir() and os.path.isdir(os.path.join(entry.path, "AstralParty_INT_Data", "il2cpp_data")):
            int_branch = entry.path
            break
    if int_branch is None:
        raise RuntimeError("没有找到国际服分支，无法重新生成补丁。")
    int_data = os.path.join(int_branch, "AstralParty_INT_Data", "com.unity.addressables", "AssetBundles")
    int_gd = os.path.join(int_data, "f19f4b57e00618a092c8dfc8aeb8d2fa", "195ea389f07018f21d9111bcee8760d5", "__data")
    int_lang = os.path.join(int_data, "9c2c156995397d00b52292463263f219", "f481ba9a0f1444c47047a9a69eff4e0e", "__data")
    if not os.path.isfile(int_gd) or not os.path.isfile(int_lang):
        raise RuntimeError("国际服日语资源尚未下载完整，请先启动国际服进入菜单。")
    state_dir = os.path.join(os.environ.get("LOCALAPPDATA", ""), "AstralPartyJpUi")
    state = patcher.State(state_dir)
    cn_targets = {}
    int_targets = {}
    for kind in ("gamedata", "langslot"):
        target = targets[kind]["path"]
        source, current_sha, record = patcher._official_source(target, state)
        cn_targets[kind] = source
    # Resolve INT before generating, so a cache/version move fails with a clear
    # message instead of silently using an old hash.
    cn_client, int_client = __import__("jp_ui_patch.addressables", fromlist=["discover"]).discover(targets["gamedata"]["game_dir"])
    int_targets["gamedata"] = int_client.resolve_bundle("GameData_INT")["path"]
    int_targets["langslot"] = int_client.resolve_bundle("Japanese")["path"]
    artifacts, _tables, _fonts = patcher.build_artifacts(
        cn_targets["gamedata"], int_targets["gamedata"], cn_targets["langslot"], int_targets["langslot"])
    os.makedirs(output_dir, exist_ok=True)
    for kind, filename in (("gamedata", "GameData_CN_jp.bundle"),
                           ("langslot", "Simplified_Chinese_slot_jp.bundle")):
        with open(os.path.join(output_dir, filename), "wb") as f:
            f.write(artifacts[kind])
    with open(os.path.join(output_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"patch_version": "1.0.0", "stats": artifacts["stats"]},
                  f, ensure_ascii=False, indent=1)
    return artifacts["stats"]
