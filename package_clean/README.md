# Astral Party 国服日语界面补丁

日文说明见 `README.ja.md`。

把国服界面文字替换为国际服官方日语文本，保留国服服务器、账号、活动与联机逻辑。

## 包含内容

- `安装日语补丁.cmd`：安装并备份原文件
- `恢复国服原版.cmd`：恢复原文件
- `payload/GameData_CN_jp.bundle`
- `payload/Simplified_Chinese_slot_jp.bundle`
- `payload/manifest.json`

补丁本体只有两个资源包，合计约 **1.09 MB**。不包含游戏原始资源，不修改 exe、DLL 或 Steam 文件。

## 使用条件

- 国服和国际服在同一个 `Astral Party` 目录下（`8vJXn6CN`、`8vJXnINT` 两个分支）。
- 国服当前版本已下载对应资源。
- 安装和恢复时关闭国服。

## 安装

双击 `安装日语补丁.cmd`。脚本会自动寻找 Steam 库中的游戏；找不到时会要求输入游戏目录。

安装器会：

1. 校验当前国服资源哈希；
2. 把原文件备份到 `%LOCALAPPDATA%\AstralPartyJpUi\manual-backup`；
3. 写入两个日语补丁资源并校验结果；
4. 提示从 Steam 启动国服。

## 恢复

双击 `恢复国服原版.cmd`。只有当前文件仍是本补丁版本时才会恢复；如果游戏更新已经换掉资源包，脚本会跳过，不会用旧备份覆盖新版本。

## 更新说明

这是当前版本的离线成品包，不包含自动重建器。

如果需要游戏更新后自行重建，请使用发布页的 `AstralParty-JP-UI-Dynamic-v1.0.0.zip` 自行更新版（需要 Python 3.8+ 和国际服资源缓存）。

- 小更新如果资源路径和资源包哈希不变，补丁继续有效。
- 如果更新更换了 `GameData_CN` 或语言资源包，安装器会拒绝写入并提示需要新版补丁。
- 维护者更新源码后重新生成两个资源包即可发布新版本；普通用户不需要安装 Python。

## 已知边界

- 这是把日语放入国服读取的文本槽位，不是切换到国际服。
- 国服专属内容、公告、活动规则等没有国际服日语译文的条目会保留中文。
- 部分活动横幅、教程插图等文字如果已经烘焙在图片里，仍可能是中文。
- 语音语言使用游戏自带切换，与本补丁无关。
- 非官方本地资源修改，请自行确认游戏条款与账号风险。

## 文件哈希

```text
GameData_CN_jp.bundle
381ea8689071c973879664dac491336ad95b871bef0aa7a5fd31b768c67a447e

Simplified_Chinese_slot_jp.bundle
135ec5baa3b893b364c6bada67cd62ce0f849858092e67ac0929f6c0016c8ba5
```

## 备份位置

```text
%LOCALAPPDATA%\AstralPartyJpUi\manual-backup
```

如果备份丢失，可在 Steam 中使用“验证游戏文件完整性”恢复。
