"""由 docs/proposal.md 產生架構圖、流程圖、proposal.tex 與 proposal.pdf。

需要 matplotlib、markdown、pymupdf（pip install markdown pymupdf）以及 Edge 或 Chrome。
執行：app/.venv/Scripts/python.exe scripts/docs/buildProposal.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
FIGURES = DOCS / "algorithm" / "figures"
BROWSERS = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "google-chrome", "msedge", "chromium")


def draw() -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans CJK TC", "DejaVu Sans"]

    def diagram(name, size, boxes, arrows):
        fig, ax = plt.subplots(figsize=size, dpi=200)
        ax.set_xlim(0, size[0])
        ax.set_ylim(0, size[1])
        ax.axis("off")
        labels = {}
        for key, (x, y, text) in boxes.items():
            labels[key] = ax.text(x, y, text, ha="center", va="center", fontsize=14,
                    bbox={"boxstyle": "round,pad=0.5", "fc": "#eef4fb", "ec": "#2c5f8a"})
        for start, end in arrows:
            a, b = boxes[start], boxes[end]
            ax.annotate("", xy=b[:2], xytext=a[:2],
                        arrowprops={"arrowstyle": "->", "color": "#444", "patchA": labels[start].get_bbox_patch(),
                                    "patchB": labels[end].get_bbox_patch(), "shrinkA": 0, "shrinkB": 0})
        fig.savefig(FIGURES / name, facecolor="white")
        plt.close(fig)

    diagram("architecture.png", (11, 6), {
        "u": (0.8, 3.0, "使用者\n瀏覽器"), "w": (2.8, 3.0, "① 網頁介面"), "a": (5.0, 3.0, "② 主應用\nFastAPI"),
        "r": (7.4, 5.3, "③ 戶外模組"), "f": (7.4, 3.6, "④ 食物模組"), "n": (7.4, 2.0, "⑤ 營養模組"),
        "v": (3.8, 0.7, "⑥ 語音與人像\n（本機未測試）"), "m": (9.9, 3.6, "⑦ 分類模型"), "k": (9.9, 2.0, "⑧ 營養分群"),
        "e": (9.9, 5.3, "天氣、路線\n公共服務"),
    }, [("u", "w"), ("w", "a"), ("a", "r"), ("a", "f"), ("a", "n"), ("a", "v"), ("f", "m"), ("n", "k"),
        ("r", "e")])
    diagram("flowchart.png", (11, 5), {
        "p": (0.9, 4.3, "食物照片"), "x": (3.0, 4.3, "MobileNetV3\n取特徵"), "c": (5.2, 4.3, "SVM 分類"),
        "q": (7.4, 4.3, "像認得的\n食物嗎？"), "y": (9.9, 4.3, "查營養與熱量"), "g": (7.4, 2.7, "否：請使用者確認\n或交給 Gemini"),
        "k": (9.9, 2.7, "菜單推薦\n附同群替換"),
        "s": (1.1, 0.9, "出發點與距離"), "h": (3.6, 0.9, "最多 5 條候選"), "t": (6.3, 0.9, "距離、爬升、坡度\n設施加權評分"),
        "b": (9.4, 0.9, "推薦總分最低者\n並說明理由"),
    }, [("p", "x"), ("x", "c"), ("c", "q"), ("q", "y"), ("q", "g"), ("y", "k"), ("s", "h"), ("h", "t"), ("t", "b")])


def tex_inline(text: str) -> str:
    links = []

    def keep(match):
        links.append(match[1])
        return f"\x00{len(links) - 1}\x00"

    text = re.sub(r"<(https?://[^>]+)>", keep, text)
    text = re.sub(r"[\\&%$#_{}~^]", lambda m: {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}",
                                             "^": r"\textasciicircum{}"}.get(m[0], "\\" + m[0]), text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\\textbf{\1}", text)
    text = re.sub(r"`(.+?)`", r"\\texttt{\1}", text)
    return re.sub("\x00(\\d+)\x00", lambda m: rf"\url{{{links[int(m[1])]}}}", text)


def to_tex(markdown_text: str) -> str:
    out = [r"% !TeX program = xelatex", r"% 由 scripts/docs/buildProposal.py 依 proposal.md 產生；請用 XeLaTeX 編譯。",
           r"\documentclass[11pt,a4paper]{article}", r"\usepackage{fontspec,xeCJK,graphicx,longtable,array,hyperref}",
           r"\usepackage[margin=2cm]{geometry}", r"\setCJKmainfont{Noto Sans CJK TC}",
           r"\setCJKmonofont{Noto Sans CJK TC}", r"\setlength{\parindent}{0pt}", r"\setlength{\parskip}{0.5em}",
           r"\sloppy", r"\begin{document}"]
    lines = markdown_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            out.append(r"\begin{verbatim}")
            i += 1
            while not lines[i].startswith("```"):
                out.append(lines[i])
                i += 1
            out.append(r"\end{verbatim}")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip("|").split("|")]
                if not all(set(c) <= set("-: ") for c in cells):
                    rows.append(cells)
                i += 1
            width = f"{0.92 / len(rows[0]):.3f}"
            spec = "|".join([rf">{{\raggedright\arraybackslash}}p{{{width}\linewidth}}"] * len(rows[0]))
            out.append(rf"{{\footnotesize\setlength{{\tabcolsep}}{{2pt}}\begin{{longtable}}{{|{spec}|}}\hline")
            out += [" & ".join(tex_inline(c) for c in row) + r" \\ \hline" for row in rows]
            out.append(r"\end{longtable}}")
            continue
        elif match := re.match(r"(#{1,3}) (.*)", line):
            title = tex_inline(match[2])
            out.append({1: rf"\begin{{center}}\Large\textbf{{{title}}}\end{{center}}",
                        2: rf"\section*{{{title}}}", 3: rf"\subsection*{{{title}}}"}[len(match[1])])
        elif match := re.match(r"!\[.*?\]\((.+?)\)", line):
            out.append(rf"\begin{{center}}\includegraphics[width=0.9\linewidth]{{{match[1]}}}\end{{center}}")
        elif re.match(r"(- |\d+\. )", line):
            environment = "itemize" if line.startswith("- ") else "enumerate"
            out.append(rf"\begin{{{environment}}}")
            while i < len(lines) and re.match(r"(- |\d+\. )", lines[i]):
                out.append(r"\item " + tex_inline(re.sub(r"^(- |\d+\. )", "", lines[i])))
                i += 1
            out.append(rf"\end{{{environment}}}")
            continue
        elif not line.startswith("<!--"):
            out.append(tex_inline(line.removeprefix("> ")))
        i += 1
    return "\n".join(out + [r"\end{document}"]) + "\n"


def to_pdf(markdown_text: str) -> None:
    import markdown
    body = markdown.markdown(markdown_text, extensions=["tables", "fenced_code"])
    body = body.replace('src="algorithm/', f'src="{(DOCS / "algorithm").as_uri()}/')
    style = """@page{size:A4;margin:16mm}
body{font-family:'Microsoft JhengHei','Noto Sans CJK TC',sans-serif;font-size:10.5pt;line-height:1.55}
h1{font-size:17pt;text-align:center}h2{font-size:13.5pt;border-bottom:1px solid #999;break-after:avoid}
p{margin:0.4em 0}img{display:block;max-width:100%;max-height:120mm;margin:0.5em auto;break-inside:avoid}
table{border-collapse:collapse;width:100%;font-size:8.5pt;margin:0.5em 0}tr{break-inside:avoid}
th,td{border:1px solid #888;padding:2px 4px;overflow-wrap:break-word}
pre{background:#f4f4f4;padding:6px;font-size:8.5pt;white-space:pre-wrap;break-inside:avoid}
code{font-family:Consolas,'Microsoft JhengHei',monospace}a{overflow-wrap:anywhere}"""
    page = f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><style>{style}</style><body>{body}</body></html>'
    browser = next(p for p in map(lambda b: shutil.which(b) or (b if Path(b).is_file() else None), BROWSERS) if p)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        source = Path(temp) / "proposal.html"
        source.write_text(page, encoding="utf-8")
        target = DOCS / "proposal.pdf"
        target.unlink(missing_ok=True)
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={Path(temp) / 'profile'}", "--allow-file-access-from-files",
                        f"--print-to-pdf={target}", source.as_uri()], check=True, timeout=120)
        for _ in range(60):  # 有些版本的啟動程式會先結束，檔案稍後才寫完
            if target.is_file():
                break
            time.sleep(1)
        assert target.is_file(), "瀏覽器沒有產生 PDF"
        time.sleep(2)


def render(folder: Path) -> None:
    import pymupdf as fitz
    folder.mkdir(parents=True, exist_ok=True)
    with fitz.open(DOCS / "proposal.pdf") as document:
        for number, page in enumerate(document, 1):
            page.get_pixmap(dpi=70).save(folder / f"page{number:02}.png")
            print(number, "字數", len(page.get_text().strip()), "圖片", len(page.get_images()))


if __name__ == "__main__":
    draw()
    text = (DOCS / "proposal.md").read_text(encoding="utf-8")
    (DOCS / "proposal.tex").write_text(to_tex(text), encoding="utf-8", newline="\n")
    to_pdf(text)
    if len(sys.argv) > 1:
        render(Path(sys.argv[1]))
