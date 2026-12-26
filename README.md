# 🧩 Decky Mod 管理器 (Decky Mod Manager)

原生 SteamOS / Bazzite 风格的 **Decky Loader** 中文 Mod 管理插件，纯手柄操作，无需切桌面模式，也不依赖 Nexus Mods 付费会员。

> Native SteamOS-styled Mod Manager plugin for **Decky Loader** (SteamOS / Bazzite / Steam Deck / Linux handhelds) with dynamic game auto-discovery, Steam covers & icons, full-screen sidebar UI, non-destructive hard-link deployment, and a built-in LAN drag-and-drop uploader.

---

## ✨ 核心特性 (Features)

- **100% 动态识别已安装游戏（零硬编码）**：
  - 自动解析 Steam 全部游戏库（含内置 SSD 与 TF/SD 卡的 `libraryfolders.vdf` + `appmanifest_*.acf`）以及非 Steam 游戏快捷方式（`shortcuts.vdf`）。
  - 实时读取 Steam 本地封面图、正方形图标（含 SteamGridDB 自定义封面）及 Steam 中文显示名称，按最近游玩自动排序。
- **自动识别游戏引擎与部署路径**：
  | 引擎 | 自动检测特征 | 默认部署目录 | 智能解包能力 |
  |---|---|---|---|
  | **UE4 / UE5** | `<Game>/Content/Paks/` | `Content/Paks/~mods` + `Binaries/Win64` + 根目录 | 自动剥离压缩包多余嵌套层级及 `~mods/` 前缀；UE4SS / DLL 自动路由至 `Win64` |
  | **RE Engine** | `re_chunk_*.pak` | `natives` + 游戏根目录 | 含 `natives/` 或 `reframework/` 自动部署到根目录 |
  | **Unity** | `UnityPlayer.dll` / `*_Data/Managed` | `BepInEx/plugins` + 根目录 | 自动识别 `BepInEx/` 结构 |
  | **Creation** | `Data/*.esm` / `*.bsa` / `*.ba2` | `Data` + 根目录 | 自动归位 |
  | **通用 PC 游戏** | 其他所有 Steam / 非 Steam 游戏 | 游戏根目录 | 自动剥离无意义单层发布目录 |
- **原生 SteamOS 双界面**：
  - **右侧快捷菜单（QAM）**：顶部游戏封面横幅卡片 + 可视化图标切游戏列表 + Mod 一键拨动开关，进游戏自动定位当前游戏。
  - **全屏 Mod 管理页**：SteamOS 原生侧边栏布局（每款游戏带图标与大封面横幅），支持切换部署路径、冲突检测提示、删除与一键还原原版。
- **无损部署引擎**：
  - 同盘采用 **硬链接（Hard Link）** 秒级部署、零额外磁盘占用，跨盘（如 SD 卡）自动回退为复制。
  - 覆盖任何原版游戏文件前自动备份到暂存区 `backups/`；禁用单个 Mod 或点击「全部禁用并恢复原版」自动按字节还原原版文件并清理空目录。
  - 实时检测已启用 Mod 之间的同名文件冲突。
- **内置局域网拖放传包网页（`http://<掌机IP>:18899`）**：
  - 电脑或手机浏览器直接打开，点击游戏封面后拖入 `.zip / .7z / .rar / .tar.*` 或多选 `.pak + .ucas + .utoc`，流式上传并自动同步到掌机菜单。
  - 支持直接扫描掌机 `~/Downloads` 与 `~/Mods/Inbox` 本地导入。
- **零 Root 权限运行**：`flags: []`，以普通用户运行，部署文件归属清晰安全。

---

## 📦 安装方法 (Installation)

### 方式一：通过 Decky Loader URL 一键安装（推荐）
1. 在掌机游戏模式下打开 **Decky Loader 设置（齿轮图标）→ 开发者（Developer）**，开启开发者模式。
2. 点击 **从 URL 安装插件（Install Plugin from URL）**，输入最新 Release ZIP 地址：
   ```text
   https://github.com/renyumeng1/decky-mod-manager/releases/latest/download/decky-mod-manager.zip
   ```
3. 点击确认安装即可在右侧快捷菜单（`...`）→ Decky 列表中看到 **🧩 Decky Mod 管理器**。

### 方式二：手动 ZIP 安装
1. 在 [Releases](https://github.com/renyumeng1/decky-mod-manager/releases) 下载最新 `decky-mod-manager.zip`。
2. 在 Decky 设置 → 开发者 → **从 ZIP 文件安装插件** 选择下载的压缩包即可。

---

## 🛠️ 目录说明

- Mod 暂存与原版备份目录：`~/Mods/DeckyModManager/games/<game_id>/`
- 本地待导入收件箱：`~/Downloads` 与 `~/Mods/Inbox`
- 局域网传包默认端口：`18899`（可在插件内随时开关外网/局域网访问；关闭后仅保留本机封面显示）

---

## 📋 环境要求

- **Decky Loader** v3 / v4（SteamOS 3.x / Bazzite / ChimeraOS 等 Linux 掌机系统）
- 压缩包解压支持：`.zip` 与 `.tar.*` 使用 Python 标准库原生解压；`.7z` / `.rar` 调用系统自带的 `7z` / `unrar`（SteamOS 默认已内置）。

---

## 说明 (Notice)

本项目使用 AI 辅助开发并在实机（微星 Claw A8 / SteamOS 3.9.5 + Decky Loader v4）完成测试与验证，以 MIT 协议开源。
