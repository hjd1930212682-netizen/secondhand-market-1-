# Author: 郝津德
"""把分段导出的 PDF 合并成一份，供 scripts/build_pdf.ps1 在导出后调用。

为什么分段：这份报告正文 28 页、附录 20 张整页截图，Word 对整篇做
ExportAsFixedFormat / SaveAs2 时会在分页重算阶段一直不返回（实测 7 分钟无产物），
而按 12 页一段导出、每段 20~40 秒即可完成，合并后的页面与原文档一致。
分段只影响导出过程，页码、页眉页脚都是 Word 排版时写死在页面里的，不受影响。

用法：python scripts/merge_pdf.py <输出.pdf> <分段1.pdf> <分段2.pdf> ...
"""

import sys

import pymupdf


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    out_path, parts = sys.argv[1], sys.argv[2:]
    merged = pymupdf.open()
    for part in parts:
        with pymupdf.open(part) as doc:
            merged.insert_pdf(doc)
    merged.save(out_path, garbage=3, deflate=True)
    print(f"合并 {len(parts)} 段，共 {merged.page_count} 页 → {out_path}")
    merged.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
