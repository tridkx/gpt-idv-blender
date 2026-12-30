"""Double-click launcher. Keep the source costume files untouched."""

from pathlib import Path
import json
import os
import shutil
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "动作工程"


def get_counts(models):
    cache = ROOT / "library_cache"
    try:
        index = json.loads((cache / "motion_counts.json").read_text(encoding="utf8"))
        if index["database"] != (cache / "motions.sqlite").stat().st_mtime_ns:
            return {}
    except (OSError, ValueError, KeyError):
        return {}
    result = {}
    for path in models:
        info = index["models"].get(path.relative_to(ROOT).as_posix(), {})
        if info.get("mtime") == path.stat().st_mtime_ns:
            result[path] = info.get("count", 0) if "tested" in info else 0
    return result


def launch():
    app = tk.Tk()
    app.title("第五人格 · 角色动作库")
    app.geometry("680x620")
    app.minsize(500, 430)
    box = ttk.Frame(app, padding=18)
    box.pack(fill="both", expand=True)
    ttk.Label(box, text="选择角色时装", font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w")
    ttk.Label(box, text="输入角色名、时装名或编号。双击列表项，在 Blender 中打开独立副本。").pack(
        anchor="w", pady=8
    )
    search = ttk.Entry(box, font=("Microsoft YaHei UI", 12))
    search.pack(fill="x")
    search.focus_set()
    footer = ttk.Frame(box)
    footer.pack(side="bottom", fill="x", pady=(12, 0))
    count = ttk.Label(footer)
    count.pack(side="left")
    area = ttk.Frame(box)
    area.pack(fill="both", expand=True, pady=(10, 0))
    scroll = ttk.Scrollbar(area)
    scroll.pack(side="right", fill="y")
    items = tk.Listbox(
        area,
        font=("Microsoft YaHei UI", 11),
        exportselection=False,
        activestyle="none",
        yscrollcommand=scroll.set,
    )
    items.pack(side="left", fill="both", expand=True)
    scroll.config(command=items.yview)
    models = sorted(
        (ROOT / "角色时装").glob("*/*.blend"),
        key=lambda p: ("[11101]" not in p.name, "初始时装" not in p.name, p.parent.name, p.name),
    )
    counts = get_counts(models)
    visible = []
    only_matched = tk.BooleanVar(value=bool(counts))

    def refresh(event=None):
        words = search.get().lower().split()
        visible.clear()
        items.delete(0, "end")
        for path in models:
            number = counts.get(path)
            if only_matched.get() and not number:
                continue
            label = f"{path.parent.name}     ·     {path.stem}"
            if all(word in label.lower() for word in words):
                visible.append(path)
                status = "未检查" if number is None else f"{number} 条" if number else "未匹配"
                items.insert("end", f"{status}     {label}")
        if visible:
            items.selection_set(0)
        count.config(text=f"{len(visible)} 套时装")

    def open_model(event=None, existing=None):
        if not existing and not items.curselection():
            return
        try:
            blender = shutil.which("blender")
            if not blender:
                raise RuntimeError("找不到 Blender，请将 Blender 5.2 加入 PATH")
            if not (ROOT / "library_cache/motions.sqlite").exists():
                raise RuntimeError("请先按 README 生成动作数据库")
            if existing:
                subprocess.Popen(
                    [
                        blender,
                        "--factory-startup",
                        existing,
                        "-P",
                        str(ROOT / "scripts/motion_library.py"),
                    ],
                    cwd=ROOT,
                )
                return
            model = visible[items.curselection()[0]]
            folder = OUTPUT / model.parent.name
            folder.mkdir(parents=True, exist_ok=True)
            number = 1
            while True:
                dest = folder / f"{model.stem} - 动作 {number:02}.blend"
                try:
                    with dest.open("xb") as out, model.open("rb") as source:
                        shutil.copyfileobj(source, out)
                    break
                except FileExistsError:
                    number += 1
            subprocess.Popen(
                [blender, "--factory-startup", str(dest), "-P", str(ROOT / "scripts/motion_library.py")],
                cwd=ROOT,
            )
            count.config(text=f"已打开副本 {number:02}")
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc))

    def browse():
        OUTPUT.mkdir(exist_ok=True)
        os.startfile(OUTPUT)

    def reopen():
        OUTPUT.mkdir(exist_ok=True)
        file = filedialog.askopenfilename(
            initialdir=OUTPUT, title="继续编辑动作工程", filetypes=[("Blender", "*.blend")]
        )
        if file:
            if not Path(file).resolve().is_relative_to(OUTPUT.resolve()):
                messagebox.showerror("请选择副本", "请在动作工程目录中选择已保存的副本")
                return
            open_model(existing=file)

    if counts:
        ttk.Checkbutton(footer, text="仅已匹配", variable=only_matched, command=refresh).pack(
            side="left", padx=6
        )
    ttk.Button(footer, text="查看动作工程", command=browse).pack(side="right", padx=6)
    ttk.Button(footer, text="继续编辑", command=reopen).pack(side="right", padx=6)
    ttk.Button(footer, text="打开时装副本", command=open_model).pack(side="right")
    search.bind("<KeyRelease>", refresh)
    app.bind("<Return>", open_model)
    items.bind("<Double-Button-1>", open_model)
    refresh()
    app.mainloop()


if __name__ == "__main__":
    launch()
