"""Discover the installed game and resolve current Addressables bundles by key.

No bundle hash, catalog build hash, or game version is hard-coded. The tool
follows the downloaded catalog and cache paths that the official launchers use.
"""
import base64
import glob
import json
import os
import re
import struct
import subprocess


class PatchError(RuntimeError):
    pass


def _take_i32(buf, pos=0):
    return struct.unpack_from("<i", buf, pos)[0], pos + 4


def _read_string1(buf, pos):
    n = buf[pos]
    return buf[pos + 1:pos + 1 + n].decode("ascii", "replace"), pos + 1 + n


def _decode_v1(buf, pos):
    t = buf[pos]
    pos += 1
    if t == 0:
        n, pos = _take_i32(buf, pos)
        return buf[pos:pos + n].decode("utf-8", "replace"), pos + n
    if t == 1:
        n, pos = _take_i32(buf, pos)
        return buf[pos:pos + n].decode("utf-16le", "replace"), pos + n
    if t == 2:
        return struct.unpack_from("<H", buf, pos)[0], pos + 2
    if t == 3:
        return struct.unpack_from("<I", buf, pos)[0], pos + 4
    if t == 4:
        return _take_i32(buf, pos)
    if t in (5, 6):
        return _read_string1(buf, pos)
    if t == 7:
        _asm, pos = _read_string1(buf, pos)
        _cls, pos = _read_string1(buf, pos)
        n, pos = _take_i32(buf, pos)
        txt = buf[pos:pos + n].decode("utf-16le", "replace")
        try:
            obj = json.loads(txt)
        except Exception:
            obj = txt
        return obj, pos + n
    raise ValueError("unknown serialized catalog type %d" % t)


def decode_catalog(path):
    """Decode the base64 bucket/key/entry arrays of an Addressables JSON catalog."""
    with open(path, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)
    bucket_bytes = base64.b64decode(raw["m_BucketDataString"])
    bucket_count, p = _take_i32(bucket_bytes)
    buckets = []
    for _ in range(bucket_count):
        offset, p = _take_i32(bucket_bytes, p)
        count, p = _take_i32(bucket_bytes, p)
        entries = list(struct.unpack_from("<%di" % count, bucket_bytes, p)) if count else []
        p += 4 * count
        buckets.append((offset, entries))
    if p != len(bucket_bytes):
        raise PatchError("unexpected Addressables bucket table layout")
    key_bytes = base64.b64decode(raw["m_KeyDataString"])
    key_count, _ = _take_i32(key_bytes)
    if key_count != bucket_count:
        raise PatchError("unexpected Addressables key table layout")
    keys = [_decode_v1(key_bytes, offset)[0] for offset, _ in buckets]
    entry_bytes = base64.b64decode(raw["m_EntryDataString"])
    extra_bytes = base64.b64decode(raw["m_ExtraDataString"])
    entry_count, p = _take_i32(entry_bytes)
    locations = []
    for _ in range(entry_count):
        vals = struct.unpack_from("<7i", entry_bytes, p)
        p += 28
        iid, provider, dep_key, dep_hash, data_idx, primary_key, rtype = vals
        data = None
        if data_idx >= 0:
            data = _decode_v1(extra_bytes, data_idx)[0]
            if isinstance(data, dict):
                data = data.get("json", data)
        locations.append({
            "internalId": raw["m_InternalIds"][iid],
            "provider": raw["m_ProviderIds"][provider],
            "dependencyKey": keys[dep_key] if dep_key >= 0 else None,
            "data": data,
            "primaryKey": keys[primary_key],
            "resourceType": raw["m_resourceTypes"][rtype]["m_ClassName"],
        })
    if p != len(entry_bytes):
        raise PatchError("unexpected Addressables entry table layout")
    resources = {}
    for (_offset, entries), key in zip(buckets, keys):
        if not isinstance(key, str):
            key = json.dumps(key, ensure_ascii=False)
        resources[key] = [locations[i] for i in entries]
    return raw, resources


def _version_key(path):
    name = os.path.basename(path)
    m = re.search(r"catalog_(\d+(?:\.\d+)*)\.json$", name)
    version = tuple(int(x) for x in m.group(1).split(".")) if m else ()
    return version, os.path.getmtime(path)


def find_latest_catalog(persistent_branch_dir):
    root = os.path.join(persistent_branch_dir, "com.unity.addressables")
    candidates = glob.glob(os.path.join(root, "catalog_*.json"))
    if not candidates:
        raise PatchError("未找到游戏内下载的 Addressables 目录：" + root)
    return max(candidates, key=_version_key)


def _find_branch(game_dir, data_folder, exe_name):
    candidates = []
    for entry in os.scandir(game_dir):
        if not entry.is_dir():
            continue
        if os.path.isdir(os.path.join(entry.path, data_folder, "il2cpp_data")):
            candidates.append(entry.path)
    if not candidates:
        raise PatchError("在游戏目录中没有找到 %s 分支：%s" % (data_folder, game_dir))
    # Prefer the one with the launcher exe, then shortest/stable directory name.
    candidates.sort(key=lambda p: (not os.path.isfile(os.path.join(p, exe_name)), len(os.path.basename(p)), p))
    return candidates[0]


def _steam_roots():
    roots = []
    try:
        import winreg
        for hive, key in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
        ):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for value in ("SteamPath", "InstallPath"):
                        try:
                            p = winreg.QueryValueEx(k, value)[0]
                            if p and p not in roots:
                                roots.append(p)
                        except FileNotFoundError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    for r in list(roots):
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                data = open(vdf, "r", encoding="utf-8", errors="ignore").read()
                for p in re.findall(r'"path"\s+"([^"]+)"', data):
                    p = p.replace("\\\\", "\\")
                    if p not in roots:
                        roots.append(p)
            except OSError:
                pass
    return roots


def find_game_dir(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("ASTRAL_PARTY_DIR")
    if env:
        candidates.append(env)
    for root in _steam_roots():
        candidates.append(os.path.join(root, "steamapps", "common", "Astral Party"))
    for p in candidates:
        if os.path.isfile(os.path.join(p, "8vJXn6CN", "AstralParty_CN.exe")) or any(
            os.path.isdir(os.path.join(e.path, "AstralParty_CN_Data", "il2cpp_data"))
            for e in os.scandir(p) if e.is_dir()
        ) if os.path.isdir(p) else False:
            return os.path.abspath(p)
    raise PatchError("未找到 Astral Party。请把游戏装在 Steam 默认库，或使用 --game-dir 指定目录。")


class Client:
    def __init__(self, game_dir, suffix, data_folder, exe_name):
        self.game_dir = game_dir
        self.suffix = suffix
        self.branch_dir = _find_branch(game_dir, data_folder, exe_name)
        self.data_dir = os.path.join(self.branch_dir, data_folder)
        self.exe_path = os.path.join(self.branch_dir, exe_name)
        self.persistent_dir = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")),
                                           "AppData", "LocalLow", "feimo", "AstralParty_" + suffix)
        self.catalog_path = find_latest_catalog(self.persistent_dir)
        self.raw_catalog, self.resources = decode_catalog(self.catalog_path)
        self.cache_roots = [
            os.path.join(self.data_dir, "com.unity.addressables", "AssetBundles"),
            os.path.join(self.persistent_dir, "com.unity.addressables", "AssetBundles"),
        ]

    def resolve_bundle(self, key):
        locs = self.resources.get(key)
        if not locs:
            raise PatchError("%s 的资源目录里没有键 %r；游戏结构可能已改变。" % (self.suffix, key))
        loc = locs[0]
        if loc["provider"].endswith("AssetBundleProvider"):
            bundle = loc
        else:
            dep = loc.get("dependencyKey")
            choices = self.resources.get(dep, []) if dep is not None else []
            bundle = next((x for x in choices if x["provider"].endswith("AssetBundleProvider")), None)
            if bundle is None:
                raise PatchError("%s 无法从 %r 解析资源包。" % (self.suffix, key))
        data = bundle.get("data")
        if not isinstance(data, dict) or not data.get("m_Hash") or not data.get("m_BundleName"):
            raise PatchError("%s 的资源 %r 缺少下载包元数据。" % (self.suffix, key))
        paths = [os.path.join(root, data["m_BundleName"], data["m_Hash"], "__data") for root in self.cache_roots]
        # Local built-in bundles are an additional fallback, though these keys are normally downloaded.
        paths.append(os.path.join(self.data_dir, "StreamingAssets", "aa", "StandaloneWindows64", data["m_Hash"] + ".bundle"))
        found = next((p for p in paths if os.path.isfile(p)), None)
        if found is None:
            raise PatchError("%s 尚未下载资源 %r（%s）。请先正常启动一次该版本并进入菜单，再运行补丁。" %
                             (self.suffix, key, data["m_Hash"]))
        return {"path": found, "hash": data["m_Hash"], "name": data["m_BundleName"],
                "size": data.get("m_BundleSize"), "key": key, "catalog": self.catalog_path,
                "catalog_build": self.raw_catalog.get("m_BuildResultHash")}


def discover(game_dir=None):
    g = find_game_dir(game_dir)
    cn = Client(g, "CN", "AstralParty_CN_Data", "AstralParty_CN.exe")
    it = Client(g, "INT", "AstralParty_INT_Data", "AstralParty_INT.exe")
    return cn, it


def find_steam_appid(game_dir):
    """Find the Steam app id from the appmanifest next to steamapps/common."""
    steamapps = os.path.dirname(os.path.dirname(os.path.abspath(game_dir)))
    if os.path.basename(steamapps).lower() != "steamapps" or not os.path.isdir(steamapps):
        return None
    for path in glob.glob(os.path.join(steamapps, "appmanifest_*.acf")):
        try:
            data = open(path, "r", encoding="utf-8", errors="ignore").read()
            if re.search(r'"installdir"\s+"Astral Party"', data, re.I):
                m = re.search(r"appmanifest_(\d+)\.acf$", path)
                return m.group(1) if m else None
        except OSError:
            pass
    return None


def launch_game(cn_client):
    appid = find_steam_appid(cn_client.game_dir)
    if appid:
        os.startfile("steam://rungameid/" + appid)
    else:
        subprocess.Popen([cn_client.exe_path], cwd=cn_client.branch_dir, close_fds=True)


def find_cn_branch(game_dir=None):
    root = find_game_dir(game_dir)
    return root, _find_branch(root, "AstralParty_CN_Data", "AstralParty_CN.exe")


def launch_cn(game_dir=None):
    root, branch = find_cn_branch(game_dir)
    appid = find_steam_appid(root)
    if appid:
        os.startfile("steam://rungameid/" + appid)
    else:
        subprocess.Popen([os.path.join(branch, "AstralParty_CN.exe")], cwd=branch, close_fds=True)
