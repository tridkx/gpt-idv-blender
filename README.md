# gpt-idv-blender

从本地《第五人格》国服安卓资源快照生成可编辑的 Blender 角色时装工程。每个文件名包含中文时装名和客户端 ID，工程内打包可解析的贴图，并保留蒙皮、材质槽和挂点。

**下载模型**请打开 [Releases](https://github.com/tridkx/gpt-idv-blender/releases)，按角色选择 ZIP。使用 Blender 5.2 打开解压得到的 `.blend`。Solid 视口默认用纹理着色，想看灰模可在视口着色下拉菜单选择“颜色 → 单一”。纱料透明度、金属和反射效果请切换到材质预览。

## 从本地快照生成

已验证 Windows、Python 3.13 和 Blender 5.2。系统需要 Git、uv 和可从终端调用的 `blender`。Python 读取本地快照，Blender 使用自身的 Python 环境组装场景。

在本仓库根目录打开 PowerShell，取得固定版本的解析器及其依赖。

```powershell
git clone https://github.com/NeoXtractor/NeoXtractor.git tools/NeoXtractor
git -C tools/NeoXtractor checkout --detach ed0986e7895b8ff364f936959fc8f6f51b29b367
$env:NEOXTRACTOR_DIR = (Resolve-Path tools/NeoXtractor).Path
uv sync --project tools/NeoXtractor --python 3.13 --frozen --no-install-project
$py = Join-Path $env:NEOXTRACTOR_DIR '.venv/Scripts/python.exe'
```

将自己取得的同一版本安卓资源按下列结构放在 `source/`。每个包应配齐索引、映射表及索引引用的各个分卷。脚本按包名配对，分卷保留客户端文件名。

```text
source/
  base/                 安装包内的基础资源
    script.idx
    script.thy
    script.thh
    ...                 配套 WPK 与各资源包
  script.idx            更新后的资源
  script.thy
  script.thh
  ...                   脚本、角色、道具、贴图等资源包及其分卷
```

使用其他快照位置时，设置 `$env:IDV_SOURCE_DIR` 为包含 `base/` 的目录。以下示例先生成一个工程，再按需扩展到整库。

```powershell
& $py scripts/costume_catalog.py
$env:IDV_COSTUME_IDS = '7217'
& $py scripts/prepare_library.py
blender -b -t 1 --factory-startup --python-exit-code 1 -P scripts/build_library.py
& $py scripts/report_library.py
```

打开 `catalog/INDEX.md` 查找结果。需要全库时，运行 `Remove-Item Env:IDV_COSTUME_IDS`，然后依次重复准备、Blender 构建和报告命令。完整首次构建结束后，运行 `& $py scripts/plan_update.py --checkpoint` 建立增量基线。

## 输出与工具

| 位置 | 用途 |
| --- | --- |
| `角色时装/<角色>/` | 每款时装一个 Blender 工程，另有可单独启用的展示和切换部件 |
| `catalog/` | 中文目录、缺件清单、逐工程验证记录与增量基线 |
| `library_cache/` | 解码缓存、装配清单与可见性预览 |
| [scripts](scripts/) | 配置解析、材质和网格转换、Blender 构建、预览、更新规划和按角色分包 |
| [维护说明](docs/维护说明.md) | 增量更新、可见性检查、缓存清理与发布 |

## 还原范围

子网格通过 GIM 材质编号、MTG 材质组和 MTL 纹理引用对应到贴图。主体、挂件和切换形态取决于本地快照实际保存的资源。构建时逐个重开文件，检查网格与内嵌贴图。游戏运行时的粒子、动画、视角相关着色和按动作切换的部件仍可能需要人工核对。
