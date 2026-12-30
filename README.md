# gpt-idv-blender

从本地《第五人格》国服安卓资源快照生成可编辑的 Blender 角色时装工程，并按主骨架匹配动作。每个文件名包含中文时装名和客户端 ID，工程内打包可解析的贴图，并保留蒙皮、材质槽和挂点。

**下载模型**请打开 [Releases](https://github.com/tridkx/gpt-idv-blender/releases)，按角色选择 ZIP。使用 Blender 5.2 打开解压得到的 `.blend`。Solid 视口默认用纹理着色，想看灰模可在视口着色下拉菜单选择“颜色 → 单一”。纱料透明度、金属和反射效果请切换到材质预览。

## 使用本地动作库

**下载动作库**：到 [motions-2026-12-30](https://github.com/tridkx/gpt-idv-blender/releases/tag/motions-2026-12-30) 下载 `motion-pack-2026-12-30.zip`，解压到已放好角色时装 ZIP 的同一目录（合并 `scripts` 与 `library_cache`），再双击 `打开动作库.cmd`。动作包包含解包并校验过的骨架和动作数据，可以脱离客户端快照直接使用已下载的时装模型；每段动作的匹配结果在打开时装时实时计算。

在已生成动作库的 Windows 工作目录双击 [打开动作库.cmd](打开动作库.cmd)。启动器需要带 Tk 的 Python 和可从终端调用的 Blender 5.2。动作库使用本地数据库，单独下载时装 ZIP 仍可查看模型。

1. 搜索角色、时装或编号，例如 `11101`。默认仅列出通过首条动作加载检查的时装。双击一行，在 `动作工程/<角色>/` 创建带序号的独立副本并打开。
2. 在 Blender 的 3D 视图按空格播放或暂停。右侧「动作库」列出匹配动作，选中后点击「加载所选动作」。可用时，面板顶部有待机、行走和跑步快捷按钮。常用名称有 `idle`（待机）、`walk`（行走）和 `run`（跑步）。展开列表底部的小三角可搜索。侧栏隐藏时按 N。
3. 按 Ctrl+S 保存。已加载的 Action 随副本保留。回到启动器点「继续编辑」可在已有副本上添加动作。直接打开保存的副本可播放当前动作，动作库面板仅在启动器打开的会话中注册。

列表数字是通过数据检查且与主骨架匹配的候选数量。共用骨架的不同角色可能看到相同列表。索引会在每套时装上试载第一条动作，未逐条验证视觉效果。未生成索引时可直接选时装，在 Blender 中检查匹配结果。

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

### 生成动作库与匹配索引

准备好 `chr_player` 和 `chr_boss` 的索引、映射表与资源分卷，并生成所需时装工程后，在同一 PowerShell 会话运行以下命令。

```powershell
& $py scripts/build_motions.py
& $py scripts/index_motions.py
```

第一步生成 `library_cache/motions.sqlite`，收录可定位的骨架与动作数据，并记录解码检查结果。第二步用四个后台 Blender 进程只读检查时装，生成 `library_cache/motion_counts.json`。动作资源更新时重跑两步。仅新增或替换时装时重跑第二步。可用以下命令抽查八套指定时装的动作切换，要求本地已生成这些工程。

```powershell
blender -b --factory-startup --python-exit-code 1 -P scripts/check_motions.py
```

## 输出与工具

| 位置 | 用途 |
| --- | --- |
| `角色时装/<角色>/` | 每款时装一个 Blender 工程，另有可单独启用的展示和切换部件 |
| `动作工程/<角色>/` | 启动器创建的可编辑时装副本，保存后包含已加载的动作 |
| `catalog/` | 中文目录、缺件清单、逐工程验证记录与增量基线 |
| `library_cache/` | 解码缓存、装配清单与可见性预览 |
| [scripts](scripts/) | 配置解析、材质和网格转换、Blender 构建、预览、更新规划和按角色分包 |
| [维护说明](docs/维护说明.md) | 增量更新、可见性检查、缓存清理与发布 |

## 还原范围

子网格通过 GIM 材质编号、MTG 材质组和 MTL 纹理引用对应到贴图。主体、挂件和切换形态取决于本地快照实际保存的资源。构建时逐个重开文件，检查网格与内嵌贴图。`face_info` 动作表声明的挂件也会补入工程：同一挂点上的多个模型（例如头与脸、头发与刘海）以及非头骨挂点上的默认部件都会保留，并按几何位置选择骨骼绑定空间或挂点变换。缺少绑定骨或源资源的条目仍会记录在 `catalog/unresolved.json`，等待人工核对。

动作库将支持的 RAWANIMA 轨道转换为主骨架的位移、缩放和四元数旋转关键帧，使用线性插值。缺少轨道的骨骼保留静置变换。鹿头的辅助骨骼 `biped_bone06` 在模型与动画骨架中的父级不同，加载时跳过该轨道。缺失骨架、未知编码和未通过数据检查的动作不进入候选列表。独立道具骨架、事件、粒子、视角相关着色及按动作切换部件仍需人工核对。
