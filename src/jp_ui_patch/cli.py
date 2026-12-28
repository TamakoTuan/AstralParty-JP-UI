"""Command line entry point for the Astral Party CN Japanese UI patch."""
import argparse
import os
import sys
import traceback

from . import addressables, known_paths, patcher


def _print_stats(stats):
    xml = stats.get("xml", {})
    print("  日语文本：%d/%d 条（新内容回退中文：%d 条）" % (
        stats.get("translated", 0), stats.get("entries", 0), stats.get("fallback", 0)))
    print("  字体映射：%d 项" % stats.get("font_key_replacements", 0))
    print("  界面 XML：%d/%d 键（回退：%s）" % (
        xml.get("translated", 0), xml.get("cn_keys", 0),
        "无" if not xml.get("fallback") else str(xml.get("fallback"))[:3]))
    print("  生成资源：%.2f MB" % ((stats.get("gamedata_bytes", 0) + stats.get("language_bytes", 0)) / 1048576.0))


def _pause_if_double_clicked():
    if sys.stdin and sys.stdin.isatty():
        try:
            input("\n按回车键退出...")
        except (EOFError, KeyboardInterrupt):
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Astral Party 国服日语界面补丁：从本机国际服资源自动生成并应用。")
    parser.add_argument("--game-dir", help="Astral Party 安装目录（通常可自动找到）")
    parser.add_argument("--state-dir", help="备份与状态目录（默认 %%LOCALAPPDATA%%\\AstralPartyJpUi）")
    parser.add_argument("--restore", action="store_true", help="恢复国服原始资源")
    parser.add_argument("--build-only", metavar="DIR", help="只生成两个补丁资源包到指定目录，不改游戏")
    parser.add_argument("--payload", metavar="DIR", help="从当前文件重新生成离线 payload 目录")
    parser.add_argument("--no-launch", action="store_true", help="应用后不自动启动国服")
    parser.add_argument("--install-payload", metavar="DIR", help="用已生成的离线 payload 安装（不解析/重建资源）")
    parser.add_argument("--version", action="store_true", help="显示补丁版本")
    args = parser.parse_args(argv)

    if args.version:
        print(patcher.PATCH_VERSION)
        return 0
    try:
        print("Astral Party 国服日语界面补丁 v%s" % patcher.PATCH_VERSION)
        if args.install_payload:
            print("正在安装离线补丁资源...")
            try:
                result = patcher.install_payload(
                    args.game_dir, args.install_payload, args.state_dir, launch=not args.no_launch)
            except patcher.PayloadOutdated as e:
                print("离线补丁与当前版本不一致，正在从本机国服/国际服文件自动重建...")
                print("原因：" + str(e))
                result = patcher.apply(args.game_dir, args.state_dir, launch=not args.no_launch)
            print("已应用：")
            for path in result["written"]:
                print("  " + path)
            if result["skipped"]:
                for item in result["skipped"]:
                    print("  跳过：" + item["target"] + "（" + item["reason"] + "）")
            print("备份目录：" + result["state_dir"])
            if result.get("launched"):
                print("已启动国服。")
            return 0
        if args.restore:
            print("正在恢复国服原始资源...")
            result = patcher.restore(args.game_dir, args.state_dir)
            for path in result["restored"]:
                print("  已恢复：" + path)
            for item in result["skipped"]:
                print("  跳过：" + item["target"] + "（" + item["reason"] + "）")
            print("恢复完成。")
            return 0

        if args.build_only:
            print("只生成补丁资源，不修改游戏...")
            result = patcher.apply(args.game_dir, args.state_dir, build_only=args.build_only, launch=False)
            print("已生成：" + result["output"])
            _print_stats(result["stats"])
            print("清单：" + os.path.join(result["output"], "manifest.json"))
            return 0

        if args.payload:
            targets = known_paths.resolve_targets(args.game_dir)
            print("正在按当前国服/国际服文件重新生成离线补丁...")
            stats = known_paths.rebuild_payload(targets, args.payload)
            _print_stats(stats)
            print("已生成：" + args.payload)
            return 0

        print("正在读取国服/国际服当前资源目录...")
        result = patcher.apply(args.game_dir, args.state_dir, launch=not args.no_launch)
        print("国服目录：" + result.get("state_dir", ""))
        if result["written"]:
            print("已更新 %d 个资源包：" % len(result["written"]))
            for path in result["written"]:
                print("  " + path)
        else:
            print("补丁已经是最新状态，无需重复写入。")
        _print_stats(result["stats"])
        print("备份目录：" + result["state_dir"])
        if result["launched"]:
            print("已启动国服。")
        else:
            print("补丁已应用，请从 Steam 启动国服。")
        return 0
    except patcher.PatchError as e:
        print("\n错误：" + str(e), file=sys.stderr)
        _pause_if_double_clicked()
        return 1
    except Exception as e:
        print("\n未预期错误：" + str(e), file=sys.stderr)
        traceback.print_exc()
        _pause_if_double_clicked()
        return 1


if __name__ == "__main__":
    sys.exit(main())
