"""Update-resilient build/apply/restore workflow for the CN Japanese UI patch."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from . import addressables, localization, table_overlay, unitybundle

PATCH_FORMAT = 1
PATCH_VERSION = "1.0.0"


class PatchError(RuntimeError):
    pass


class PayloadOutdated(PatchError):
    """The packaged two-file payload no longer matches this game version."""


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_atomic(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".jpui-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _copy_atomic(src, dst):
    _write_atomic(dst, open(src, "rb").read())


def _looks_japanese(data, minimum=50):
    text = data.decode("utf-8", "ignore")
    count = sum(1 for c in text if "\u3040" <= c <= "\u30ff")
    return count >= minimum


def _game_running(exe_name):
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            ["tasklist", "/NH", "/FI", "IMAGENAME eq " + exe_name],
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        return exe_name.lower() in out.decode("mbcs", "ignore").lower()
    except Exception:
        return False


class State:
    def __init__(self, root):
        self.root = root
        self.path = os.path.join(root, "state.json")
        self.backup_dir = os.path.join(root, "backups")
        self.data = {"format": PATCH_FORMAT, "patch_version": PATCH_VERSION, "targets": {}}
        if os.path.isfile(self.path):
            with open(self.path, "r", encoding="utf-8-sig") as f:
                self.data.update(json.load(f))

    @property
    def targets(self):
        return self.data.setdefault("targets", {})

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        _write_atomic(self.path, (json.dumps(self.data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))

    def backup_for(self, original_sha):
        return os.path.join(self.backup_dir, original_sha + ".bundle")

    def ensure_backup(self, target, original_sha):
        backup = self.backup_for(original_sha)
        os.makedirs(self.backup_dir, exist_ok=True)
        if os.path.isfile(backup):
            if _sha256_file(backup) != original_sha:
                raise PatchError("已有备份损坏，请检查：" + backup)
        else:
            _copy_atomic(target, backup)
        return backup


def _target_key(path):
    return os.path.normcase(os.path.abspath(path))


def _official_source(target, state):
    """Return (path containing official bytes, current sha, existing record)."""
    current_sha = _sha256_file(target)
    key = _target_key(target)
    record = state.targets.get(key)
    if record and record.get("patched_sha256") == current_sha:
        backup = os.path.join(state.root, record.get("backup", ""))
        if not os.path.isfile(backup) or _sha256_file(backup) != record.get("original_sha256"):
            raise PatchError("当前缓存是补丁版，但找不到可用的原始备份。请在 Steam 中验证游戏文件后重试。")
        return backup, current_sha, record
    return target, current_sha, None


def _validate_current_is_official(kind, source_path, assets_or_payload):
    if kind == "gamedata":
        # A CN-official GameData has Chinese in the fields CN reads. A previously
        # applied overlay has kana there; refuse to silently back that up as official.
        sample = assets_or_payload.get("STRSettings", b"")
        if sample and _looks_japanese(sample):
            raise PatchError("检测到国服缓存已被其他补丁修改且没有备份。请先在 Steam 验证游戏文件，再运行本补丁。")
    elif kind == "langslot":
        payload = assets_or_payload.get("Simplified Chinese", b"") if isinstance(assets_or_payload, dict) else assets_or_payload
        if _looks_japanese(payload, minimum=1000):
            raise PatchError("检测到语言资源已被其他补丁修改且没有备份。请先在 Steam 验证游戏文件。")


def build_artifacts(cn_gamedata_path, int_gamedata_path, cn_lang_path, int_lang_path):
    cn_assets = unitybundle.text_assets(cn_gamedata_path)
    int_assets = unitybundle.text_assets(int_gamedata_path)
    cn_lang_assets = unitybundle.text_assets(cn_lang_path)
    int_lang_assets = unitybundle.text_assets(int_lang_path)
    if "Font" not in cn_assets or "Font" not in int_assets:
        raise PatchError("配置表中缺少 Font，游戏数据结构可能已改变。")
    if "Simplified Chinese" not in cn_lang_assets or "Japanese" not in int_lang_assets:
        raise PatchError("语言资源键发生变化（需要 Simplified Chinese / Japanese）。")
    cn_tables = {name + ".bin": payload for name, payload in cn_assets.items()}
    int_tables = {name + ".bin": payload for name, payload in int_assets.items()}
    patched_tables, stats, samples = table_overlay.build_str_replacements(cn_tables, int_tables)
    totals = {k: sum(r.get(k, 0) for r in stats) for k in ("entries", "translated", "fallback")}
    if len(patched_tables) < 10 or totals["translated"] < 100:
        raise PatchError("日语文本匹配异常（表=%d，翻译=%d），游戏结构可能已改变。" % (
            len(patched_tables), totals["translated"]))
    if totals["translated"] / max(totals["entries"], 1) < 0.20:
        raise PatchError("日语翻译匹配率过低，已中止写入。")

    font_patched, font_changes = table_overlay.patch_font_keys(cn_assets["Font"])
    merged_xml, xml_stats = localization.merge_fairygui_xml(
        cn_lang_assets["Simplified Chinese"], int_lang_assets["Japanese"])
    if xml_stats["translated"] < 10:
        raise PatchError("日语界面 XML 与国服键值不兼容。")

    replacements = {name[:-4]: payload for name, payload in patched_tables.items()}
    replacements["Font"] = font_patched
    gamedata_bytes = unitybundle.repack_textassets(cn_gamedata_path, replacements)
    lang_bytes = unitybundle.repack_textassets(cn_lang_path, {"Simplified Chinese": merged_xml})

    # Read the results back before any write to the game.
    g_check = unitybundle.text_assets_from_bytes(gamedata_bytes)
    l_check = unitybundle.text_assets_from_bytes(lang_bytes)
    if l_check.get("Simplified Chinese") != merged_xml:
        raise PatchError("语言包重新打包校验失败。")
    if not _looks_japanese(g_check.get("STRSettings", b"")):
        raise PatchError("配置表重新打包后未检测到日语文本。")

    stats_summary = {
        "tables": len(patched_tables),
        "entries": totals["entries"],
        "translated": totals["translated"],
        "fallback": totals["fallback"],
        "font_key_replacements": font_changes,
        "xml": xml_stats,
        "fallback_samples": samples,
        "gamedata_bytes": len(gamedata_bytes),
        "language_bytes": len(lang_bytes),
    }
    return {
        "gamedata": gamedata_bytes,
        "langslot": lang_bytes,
        "stats": stats_summary,
    }, patched_tables, font_changes


def apply(game_dir=None, state_dir=None, build_only=None, launch=False):
    cn, it = addressables.discover(game_dir)
    if not build_only and _game_running(os.path.basename(cn.exe_path)):
        raise PatchError("国服正在运行，请先退出游戏。")
    cn_gd = cn.resolve_bundle("GameData_CN")
    cn_lang = cn.resolve_bundle("Simplified Chinese")
    int_gd = it.resolve_bundle("GameData_INT")
    int_lang = it.resolve_bundle("Japanese")

    state = State(state_dir or default_state_dir())
    sources = {}
    records = {}
    for kind, target in (("gamedata", cn_gd["path"]), ("langslot", cn_lang["path"])):
        source, current_sha, record = _official_source(target, state)
        sources[kind] = source
        records[kind] = (current_sha, record)
        source_assets = unitybundle.text_assets(source)
        _validate_current_is_official(kind, source, source_assets)

    artifacts, patched_tables, font_changes = build_artifacts(
        sources["gamedata"], int_gd["path"], sources["langslot"], int_lang["path"])

    if build_only:
        os.makedirs(build_only, exist_ok=True)
        gpath = os.path.join(build_only, "GameData_CN_jp.bundle")
        lpath = os.path.join(build_only, "Simplified_Chinese_slot_jp.bundle")
        _write_atomic(gpath, artifacts["gamedata"])
        _write_atomic(lpath, artifacts["langslot"])
        manifest = {
            "patch_version": PATCH_VERSION,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "game_dir": cn.game_dir,
            "cn_catalog": cn.catalog_path,
            "cn_catalog_build": cn.raw_catalog.get("m_BuildResultHash"),
            "int_catalog": it.catalog_path,
            "int_catalog_build": it.raw_catalog.get("m_BuildResultHash"),
            "stats": artifacts["stats"],
            "expected_official": {
                "gamedata": _sha256_file(sources["gamedata"]),
                "langslot": _sha256_file(sources["langslot"]),
            },
            "files": {
                "GameData_CN_jp.bundle": hashlib.sha256(artifacts["gamedata"]).hexdigest(),
                "Simplified_Chinese_slot_jp.bundle": hashlib.sha256(artifacts["langslot"]).hexdigest(),
            },
        }
        _write_atomic(os.path.join(build_only, "manifest.json"),
                      (json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        return {"mode": "build-only", "output": build_only, "stats": artifacts["stats"], "manifest": manifest}

    written = []
    for kind, bundle in (("gamedata", cn_gd), ("langslot", cn_lang)):
        target = bundle["path"]
        current_sha, old_record = records[kind]
        new_bytes = artifacts[kind]
        new_sha = hashlib.sha256(new_bytes).hexdigest()
        if current_sha != new_sha:
            original_sha = old_record.get("original_sha256") if old_record else current_sha
            backup = state.ensure_backup(sources[kind], original_sha)
            _write_atomic(target, new_bytes)
            written.append(target)
        else:
            original_sha = old_record.get("original_sha256") if old_record else current_sha
            backup = state.ensure_backup(sources[kind], original_sha)
        state.targets[_target_key(target)] = {
            "original_sha256": original_sha,
            "patched_sha256": new_sha,
            "backup": os.path.relpath(backup, state.root),
            "kind": kind,
            "cn_catalog": os.path.basename(cn.catalog_path),
            "cn_catalog_build": cn.raw_catalog.get("m_BuildResultHash"),
            "patched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    state.data["last_run"] = {
        "patch_version": PATCH_VERSION,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cn_catalog_build": cn.raw_catalog.get("m_BuildResultHash"),
        "int_catalog_build": it.raw_catalog.get("m_BuildResultHash"),
        "stats": artifacts["stats"],
    }
    state.save()

    launched = False
    if launch:
        addressables.launch_game(cn)
        launched = True
    return {
        "mode": "apply",
        "written": written,
        "stats": artifacts["stats"],
        "state_dir": state.root,
        "launched": launched,
        "cn_catalog": cn.catalog_path,
        "int_catalog": it.catalog_path,
    }


def restore(game_dir=None, state_dir=None):
    cn, _ = addressables.discover(game_dir)
    if _game_running(os.path.basename(cn.exe_path)):
        raise PatchError("国服正在运行，请先退出游戏。")
    state = State(state_dir or default_state_dir())
    restored, skipped = [], []
    for key, record in list(state.targets.items()):
        target = key
        if not os.path.isfile(target):
            skipped.append({"target": target, "reason": "文件不存在"})
            continue
        current = _sha256_file(target)
        if current == record.get("original_sha256"):
            skipped.append({"target": target, "reason": "已经是原始版本"})
            continue
        backup = os.path.join(state.root, record.get("backup", ""))
        if current != record.get("patched_sha256"):
            skipped.append({"target": target, "reason": "游戏已更新或文件被替换，未覆盖"})
            continue
        if not os.path.isfile(backup) or _sha256_file(backup) != record.get("original_sha256"):
            skipped.append({"target": target, "reason": "备份缺失或损坏"})
            continue
        _copy_atomic(backup, target)
        restored.append(target)
        state.targets.pop(key, None)
    state.data["last_restore"] = time.strftime("%Y-%m-%d %H:%M:%S")
    state.save()
    return {"mode": "restore", "restored": restored, "skipped": skipped, "state_dir": state.root}


STATIC_EXPECTED = {
    "gamedata": "4a0715c43e6a07bae29a92498c68020070ea73705e4f17dcb31a82975529d181",
    "langslot": "9a06217718338a59b040ee238a3068471d839eae3cab4ed892595b099e9d6078",
}


def install_payload(game_dir=None, payload_dir=None, state_dir=None, launch=False):
    """Install the two prebuilt, already-validated bundle files."""
    game_root, branch = addressables.find_cn_branch(game_dir)
    cn_exe = os.path.join(branch, "AstralParty_CN.exe")
    if _game_running(os.path.basename(cn_exe)):
        raise PatchError("国服正在运行，请先退出游戏。")
    payload_dir = os.path.abspath(payload_dir)
    expected = dict(STATIC_EXPECTED)
    manifest_path = os.path.join(payload_dir, "manifest.json")
    if os.path.isfile(manifest_path):
        try:
            manifest = json.load(open(manifest_path, "r", encoding="utf-8-sig"))
            expected.update({k.lower(): v.lower() for k, v in manifest.get("expected_official", {}).items()})
        except Exception:
            pass
    files = {
        "gamedata": ("GameData_CN_jp.bundle", "be8a6f7fa87357b26096b5a0ada25e0b", "c93e0fa9c3853eb790aaf14223731604"),
        "langslot": ("Simplified_Chinese_slot_jp.bundle", "d708472a611c14032aa4d70e96daa433", "86b16395c1f06d5bff7463e8e685ed13"),
    }
    cache = os.path.join(branch, "AstralParty_CN_Data", "com.unity.addressables", "AssetBundles")
    state = State(state_dir or default_state_dir())
    written, skipped = [], []
    for kind, (name, bundle_name, bundle_hash) in files.items():
        payload_path = os.path.join(payload_dir, name)
        target = os.path.join(cache, bundle_name, bundle_hash, "__data")
        if not os.path.isfile(payload_path):
            raise PatchError("分发包缺少：" + payload_path)
        if not os.path.isfile(target):
            raise PayloadOutdated("国服资源包路径已变化：" + target)
        current = _sha256_file(target)
        new_sha = _sha256_file(payload_path)
        if current == new_sha:
            skipped.append({"target": target, "reason": "已是补丁版本"})
            continue
        record = state.targets.get(_target_key(target))
        if record and record.get("patched_sha256") == current:
            official_path = os.path.join(state.root, record.get("backup", ""))
            official_hash = record.get("original_sha256", "")
            if not os.path.isfile(official_path) or _sha256_file(official_path) != official_hash:
                raise PatchError("当前缓存是补丁版，但原始备份缺失或损坏。请在 Steam 验证游戏文件。")
        else:
            official_path, official_hash = target, current
            if kind == "gamedata":
                assets = unitybundle.text_assets(target)
                if _looks_japanese(assets.get("STRSettings", b"")):
                    raise PatchError("当前缓存已被其他补丁修改且没有备份。请先在 Steam 验证游戏文件。")
            else:
                payload = unitybundle.text_assets(target).get("Simplified Chinese", b"")
                if _looks_japanese(payload, minimum=1000):
                    raise PatchError("当前缓存已被其他补丁修改且没有备份。请先在 Steam 验证游戏文件。")
        if expected.get(kind) and official_hash != expected[kind]:
            raise PayloadOutdated("国服资源包版本已变化：" + kind)
        backup = state.ensure_backup(official_path, official_hash)
        _write_atomic(target, open(payload_path, "rb").read())
        if _sha256_file(target) != new_sha:
            raise PatchError("写入校验失败：" + target)
        state.targets[_target_key(target)] = {
            "original_sha256": official_hash,
            "patched_sha256": new_sha,
            "backup": os.path.relpath(backup, state.root),
            "kind": kind,
            "patched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        written.append(target)
    state.data["last_run"] = {"patch_version": PATCH_VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": "payload"}
    state.save()
    if launch:
        addressables.launch_cn(game_root)
    return {"mode": "payload", "written": written, "skipped": skipped, "state_dir": state.root, "launched": bool(launch)}


def default_state_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "AstralPartyJpUi")
