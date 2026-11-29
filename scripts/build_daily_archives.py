"""按「人 × D 阶段」生成 4 个提交归档压缩包（只读 git，不改动仓库）。

用法：
    .venv\\Scripts\\python.exe scripts/build_daily_archives.py

产物：项目同级的 交付_按日提交\\ 下 4 个 ZIP + _mapping\\（可复算凭证）。
每个 ZIP 只放该成员当天**实际提交到 GitHub 的文件在当时提交后的 blob**，
按阶段目录 → 每条提交一个子目录组织，不做去重、不覆盖、不取工作区最终版。

归 D 规则、阶段字典、边界提交裁定、计划日对照全部内嵌为常量（与产品经理
定稿的 4 份 CSV 逐字一致），同时原样落盘到 _mapping\\ 供复核。
"""
from __future__ import annotations

import csv
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT.parent / "交付_按日提交"
MAPPING_DIR = OUTPUT_ROOT / "_mapping"
STAGING_ROOT = Path(tempfile.gettempdir()) / "daily-archives-staging"
PLAN_DOC = PROJECT_ROOT / "docs" / "Git提交计划.md"

# ---------------------------------------------------------------- 定稿映射 CSV

STAGE_DICT_CSV = """实际日,目录码,阶段中文名,时段窗起,时段窗止,计划日期,匹配线索_type,匹配线索_路径关键词,承担人,是否非D,备注
2026-11-19,D01,D1 工程基线与数据模型,23:54,23:59,2026-11-19,chore(工程);feat(数据库);feat(数据);docs(工程);docs(过程);chore(交付),.gitignore;requirements.txt;.env.example;pytest.ini;app/config.py;app/database.py;app/models/;sql/init.sql;seed.py;scripts/init_db.py;scripts/package.py;docs/分工说明.md;docs/Git提交计划.md;docs/进度日志.md,郝津德,否,计划与实际日一致;P0 单阶段直通;当日 6 条提交全归郝津德
2026-11-20,X_环境打通,环境打通：MySQL 8.0 接入,00:02,00:29,无,docs(工程);fix(测试);feat(工程);fix(交付);docs(过程),docs/Git远程推送.md;README.md;tests/test_mysql_concurrency.py;scripts/start_mysql.py;scripts/start-mysql.bat;scripts/install-mysql-service.bat;scripts/package.py;docs/分工说明.md;docs/Bug追踪.md;docs/进度日志.md,郝津德;安远,是,非 D 阶段;进度日志 2026-11-20 有独立节;计划表未列;Q4 裁定单列
2026-11-20,X_设计补强,设计补强：四张图与两份文档,09:00,09:02,2026-11-20,fix(订单);docs(设计);chore(交付);docs(工程),app/services/order_state.py;docs/figures/fig1_er.png;docs/figures/fig2_architecture.png;docs/figures/fig3_modules.png;docs/figures/fig4_order_state.png;docs/实验报告草稿.md;docs/接口文档.md;docs/系统设计.md;docs/进度日志.md;scripts/make_figures.py;scripts/package.py;docs/Git提交计划.md,郝津德;安远,是,非 D 阶段;计划表 11/20 设计补强;Q4 裁定单列不与 X_环境打通 合并
2026-11-20,D02,D2 基建层：鉴权、异常与日志,22:37,22:39,2026-11-21,feat(基建);docs(过程),app/core/;app/main.py;app/routers/system.py;app/schemas/;README.md;docs/Git提交计划.md;docs/进度日志.md,郝津德,否,计划日 2026-11-21 与实际 2026-11-20 不一致;计划表自注已于 11/20 晚提前完成
2026-11-21,D03,D3 用户与商品模块入库,23:37,23:38,2026-11-21,feat(用户);feat(商品);docs(过程),app/routers/auth.py;app/routers/users.py;app/services/users.py;frontend/js/;frontend/css/style.css;frontend/pages/index.html;frontend/pages/login.html;frontend/pages/register.html;frontend/pages/profile.html;app/routers/goods.py;app/services/goods.py;frontend/pages/publish.html;frontend/pages/goods-list.html;docs/Git提交计划.md;docs/进度日志.md,王昱皓;杨云凇;郝津德,否,计划与实际日一致;当日另含 X_核对 阶段
2026-11-21,X_核对,收尾核对与历史恢复,23:41,23:44,无,fix(交付);chore(工程);docs(过程),scripts/package.py;frontend/uploads/.gitkeep;docs/进度日志.md,郝津德,是,非 D 阶段;进度日志 11-21 晚节标题;40c12c0 的 D2 收尾核对 不作 P1 锚点
2026-11-22,D04,D4 详情页多图与订单事务,20:05,20:09,2026-11-23,feat(商品);feat(订单);docs(过程),app/routers/upload.py;frontend/pages/goods-detail.html;frontend/pages/my-goods.html;frontend/pages/my-orders.html;frontend/js/pages.js;app/routers/orders.py;app/services/order_state.py;app/services/orders.py;docs/Git提交计划.md;docs/接口文档.md;docs/进度日志.md,杨云凇;郝津德,否,P0 单阶段直通;计划日 2026-11-23 与实际 2026-11-22 不一致
2026-11-24,D05,D5 消息、收藏与评价入库,16:23,16:23,2026-11-24,feat(消息);feat(评价);docs(过程),app/routers/favorites.py;app/routers/messages.py;app/services/presenters.py;app/services/social.py;frontend/pages/favorites.html;frontend/pages/messages.html;frontend/pages/order-detail.html;frontend/js/pages.js;app/routers/reviews.py;frontend/pages/review.html;docs/Git提交计划.md;docs/进度日志.md,郝津德;安远,否,计划与实际日一致;与 D06 同日两簇
2026-11-24,D06,D6 404 页与全站样式收口,21:27,21:27,2026-11-25,style(前端);docs(过程),frontend/pages/404.html;frontend/css/style.css;frontend/js/common.js;frontend/js/pages.js;docs/Git提交计划.md;docs/进度日志.md,王昱皓,否,计划日 2026-11-25 与实际 2026-11-24 不一致;与 D05 同日两簇
2026-11-25,D07,D7 全员联调修复,20:05,20:22,2026-11-26,fix(前端);fix(商品);fix(订单);fix(评价);refactor(消息);docs(过程),frontend/css/style.css;frontend/js/common.js;frontend/js/pages.js;app/services/goods.py;app/services/orders.py;app/routers/reviews.py;app/services/reviews.py;app/services/social.py;docs/系统设计.md;docs/Git提交计划.md;docs/分工说明.md;docs/接口文档.md;docs/进度日志.md,郝津德;王昱皓;杨云凇;安远,否,P0 单阶段直通;计划日 2026-11-26 与实际 2026-11-25 不一致;全员 7 条提交
2026-11-27,D08,D8 认证与商品用例补全,09:58,10:00,2026-11-27,fix(用户);test(质量);docs(过程),app/schemas/__init__.py;tests/conftest.py;tests/test_auth.py;tests/test_goods.py;README.md;docs/Bug追踪.md;docs/Git提交计划.md;docs/实验报告草稿.md;docs/进度日志.md,郝津德;安远,否,计划与实际日一致;同日三簇之一
2026-11-27,D09,D9 异常流用例与上传安全,18:27,18:27,2026-11-28,test(质量);docs(过程),tests/test_orders.py;tests/test_flow.py;tests/test_api.py;tests/test_upload.py;docs/Bug追踪.md;README.md;docs/实验报告草稿.md;docs/进度日志.md,安远,否,计划日 2026-11-28 与实际 2026-11-27 不一致;计划外新增 tests/test_upload.py
2026-11-27,D10,D10 报告正文生成与七张图入册,18:39,18:44,2026-11-29,fix(图表);docs(报告);chore(交付),docs/figures/fig3_modules.png;docs/系统设计.md;scripts/make_figures.py;docs/实验报告.docx;docs/实验报告.pdf;docs/进度日志.md;scripts/make_report.py;scripts/package.py,安远;郝津德,否,计划日 2026-11-29 与实际 2026-11-27 不一致;c1f2190 计划表另记 D11 见例外清单
2026-11-28,D11,D11 按新版封面与章节规范重排报告,01:07,02:50,2026-11-30,docs(图表);docs(报告);fix(报告);fix(图表),docs/figures/;docs/实验报告.docx;docs/实验报告.pdf;docs/实验报告草稿.md;docs/系统设计.md;docs/进度日志.md;scripts/make_figures.py;scripts/make_report.py;scripts/build_pdf.ps1;README.md;.gitignore;docs/Git提交计划.md,安远;郝津德,否,计划日 2026-11-30 与实际 2026-11-28 不一致;计划表自注 11/27 晚提前完成 但报告重排实际在 11-28 凌晨
2026-11-28,X_收尾,收尾：截图素材流程与库还原,20:22,21:57,无,feat(交付);docs(交付);fix(交付);style(注释);docs(进度);docs(报告);docs(截图),.gitignore;scripts/clean_screenshots.py;scripts/package.py;docs/screenshots/README.md;docs/截图操作说明.md;docs/进度日志.md;README.md;docs/实验报告.docx;docs/实验报告.pdf;scripts/;app/;tests/,郝津德,是,非 D 阶段;计划表仅 D1-D11;ad464b8 含 D12 收尾记录 不作 P1 锚点 不新增 D12 目录;f71e27f 按时段窗归本阶段
2026-11-29,X_截图归档,截图归档：20 张齐、交付包清残留,13:08,15:04,无,docs(截图);docs(收尾),docs/截图操作说明.md;docs/进度日志.md;scripts/package.py,郝津德,是,非 D 阶段;计划表未列;20 张截图 PNG 从未提交 GitHub 本阶段仅含截图操作说明等文档;Q2 裁定截图不进包
"""

PRIORITY_CSV = """优先级,触发条件,动作,归属依据标签,备注
P0,该自然日在阶段字典中只映射 1 个阶段（2026-11-19;2026-11-22;2026-11-25;2026-11-29）,该日全部提交直接归入该唯一阶段且不再执行 P1-P3,单阶段直通,覆盖 6+4+7+10=27 条提交
P1,subject 匹配 记录 D[0-9]+ 或 补记 D[0-9]+ 或 D[0-9]+ 完成情况 且编号在 D01-D11 内,归入该 D 编号对应阶段且优先级高于 P2,显式锚点,反例一 40c12c0 的 D2 收尾核对 不作锚点 属 X_核对;反例二 ad464b8 的 D12 收尾记录 不作锚点 因 D12 不在字典内 属 X_收尾;锚点必须是 记录 或 补记 在前 且编号存在
P2,多阶段日且提交时间戳落在阶段字典某行的时段窗起至时段窗止闭区间内 且 type 或 路径线索不矛盾,归入该时段窗对应阶段,时段+线索命中,时段窗按 HH:MM 字符串比较 起<=t<=止;起止相同的同分钟阶段同样按闭区间判定;若命中多个窗口或线索矛盾则转 P3
P3,P0-P2 均未命中 或 时间戳落在两窗之间 或 线索矛盾 或 存在多解,归入 X_待确认_{实际日} 目录 清单归属依据写待确认 不猜不并不丢,⚠ 待确认,当前已知 1 条 62a26f7 于 2026-11-27 18:22 郝津德;生成目录 X_待确认_2026-11-27;兜底目录由本规则动态生成 不在阶段字典静态 16 行内
"""

BOUNDARY_CSV = """提交短hash,提交时间,作者,subject,候选阶段,建议归属,理由
62a26f7,2026-11-27 18:22:43,郝津德,docs(交付): 更正王昱皓与安远的学号,D08;D09;D10;X_待确认,X_待确认_2026-11-27,改 docs/分工说明.md 未被 D08 D09 D10 计划范围覆盖;时间戳 18:22 落在两窗之间 P2 不命中;按 P3 单列待确认
f71e27f,2026-11-28 21:01:15,郝津德,docs(报告): 按新注释规范重新导出 docx 与 PDF,D11;X_收尾,X_收尾_2026-11-28,subject 与 D11 线索相似 但时间戳 21:01 落在 X_收尾 窗 20:22-21:57 内;Q6 裁定按 P2 时段窗优先归 X_收尾;清单备注标注冲突
40c12c0,2026-11-21 23:44:21,郝津德,docs(过程): D2 收尾核对接口与鉴权，记录回退提交的恢复过程,D02;X_核对,X_核对_2026-11-21,subject 含 D2 但为 D2 收尾核对 非 记录 D2 模式 P1 不命中;时间戳 23:44 落在 X_核对 窗内
c1f2190,2026-11-27 18:44:27,郝津德,chore(交付): 交付包同时放入报告 PDF 并更新待办清单,D10;D11,D10_2026-11-27,时间戳 18:44 落在 D10 窗 18:39-18:44 内;chore(交付) 属 D10 报告产出配套;计划表另记 D11;清单备注需标注该冲突
"""

PLAN_DATE_CSV = """阶段,计划日,实际日,依据原文摘录
D2,2026-11-21,2026-11-20,（已于 11/20 晚提前完成）
D4,2026-11-23,2026-11-22,（已于 11/22 提前完成）
D6,2026-11-25,2026-11-24,（已于 11/24 提前完成）
D7,2026-11-26,2026-11-25,（已于 11/25 完成 5 条提交）
D9,2026-11-28,2026-11-27,（已于 11/27 晚提前完成 计划外新增 tests/test_upload.py）
D10,2026-11-29,2026-11-27,（已于 11/27 提前完成 改用 make_report.py 脚本生成）
D11,2026-11-30,2026-11-28,（计划表自注 11/27 晚提前完成 但报告重排实际在 11-28 凌晨）
X_截图归档,无,2026-11-29,Git提交计划.md 仅列 D1-D11 未列此阶段
"""

MEMBERS: list[tuple[str, str, int]] = [
    ("郝津德", "haojinde@stu.edu.cn", 56),
    ("王昱皓", "wangyuhao@stu.edu.cn", 4),
    ("杨云凇", "yangyunsong@stu.edu.cn", 4),
    ("安远", "anyuan@stu.edu.cn", 10),
]

P0_DAYS = {"2026-11-19", "2026-11-22", "2026-11-25", "2026-11-29"}
EXPECTED_DAYS = {
    "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22",
    "2026-11-24", "2026-11-25", "2026-11-27", "2026-11-28", "2026-11-29",
}
ARCHIVE_NOTE = (
    "本包仅收录当天实际提交到 GitHub 的文件；20 张界面截图未提交到 GitHub，"
    "故不在本包内，截图进报告由另一条需求处理。"
)
BRACE_RE = re.compile(r"\{([^{}]+)\}")
ANCHOR_RE = re.compile(r"(?:记录|补记)\s*D(\d{1,2})(?!\d)")
TYPE_MODULE_RE = re.compile(r"^([A-Za-z]+)\(([^)]*)\)")
ILLEGAL_RE = re.compile(r'[<>:"/\\|?*()\[\]{}]')
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")


@dataclass(frozen=True)
class Stage:
    """阶段字典中的一行。"""
    day: str
    code: str
    name: str
    start: str
    end: str
    plan_date: str
    types: tuple[str, ...]
    paths: tuple[str, ...]
    owners: tuple[str, ...]
    is_x: bool
    note: str

    @property
    def dir_name(self) -> str:
        """阶段目录名 = 目录码_实际日。"""
        return f"{self.code}_{self.day}"


@dataclass
class Change:
    """一次提交中的一个变更文件。"""
    status: str
    path: str
    blob: bytes = b""
    sha256: str = ""
    size: int = 0
    dropped: bool = False


@dataclass
class Commit:
    """一条 git 提交。"""
    sha: str
    short7: str
    author_name: str
    author_email: str
    iso: str
    day: str
    hhmm: str
    hhmmss: str
    subject: str
    changes: list[Change] = field(default_factory=list)
    stage: Stage | None = None
    basis: str = ""
    note: str = ""
    clue: bool = False
    subdir: str = ""


def git(args: list[str]) -> bytes:
    """执行只读 git 命令并返回原始 stdout 字节。"""
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} 失败：{result.stderr.decode('utf-8', 'replace')}"
        )
    return result.stdout


def decode_utf8(raw: bytes) -> str:
    """按 UTF-8 解码 git 输出。"""
    return raw.decode("utf-8")


def parse_stage_dict() -> list[Stage]:
    """解析内嵌的阶段字典 CSV。"""
    rows = list(csv.reader(STAGE_DICT_CSV.splitlines()))
    header = rows[0]
    stages: list[Stage] = []
    for row in rows[1:]:
        if not row or len(row) != len(header):
            continue
        item = dict(zip(header, row))
        stages.append(
            Stage(
                day=item["实际日"],
                code=item["目录码"],
                name=item["阶段中文名"],
                start=item["时段窗起"],
                end=item["时段窗止"],
                plan_date=item["计划日期"],
                types=tuple(x for x in item["匹配线索_type"].split(";") if x),
                paths=tuple(x for x in item["匹配线索_路径关键词"].split(";") if x),
                owners=tuple(x for x in item["承担人"].split(";") if x),
                is_x=item["是否非D"] == "是",
                note=item["备注"],
            )
        )
    return stages


def parse_plan_scopes() -> dict[str, list[str]]:
    """从 docs/Git提交计划.md 表格抽取各阶段「当日提交范围」里的反引号路径。"""
    scopes: dict[str, list[str]] = defaultdict(list)
    text = PLAN_DOC.read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] in {"日期", ""} or cells[0].startswith("-"):
            continue
        stage_cell, scope_cell = cells[1], cells[3]
        match = re.fullmatch(r"D(\d+)", stage_cell)
        if match:
            code = f"D{int(match.group(1)):02d}"
        elif "设计补强" in stage_cell:
            code = "X_设计补强"
        else:
            code = stage_cell
        scopes[code].extend(re.findall(r"`([^`]+)`", scope_cell))
    return scopes


def expand_braces(item: str) -> list[str]:
    """展开花括号，如 app/routers/{orders,users}.py → 两个路径。"""
    match = BRACE_RE.search(item)
    if not match:
        return [item]
    prefix, suffix = item[: match.start()], item[match.end() :]
    result: list[str] = []
    for choice in match.group(1).split(","):
        result.extend(expand_braces(prefix + choice.strip() + suffix))
    return result


def is_excluded(path: str, tracked: set[str]) -> bool:
    """按 Q2/口径判断是否排除该文件。"""
    if path.startswith((".git/", ".venv/", "docs/_preview/")):
        return True
    if path == ".env" or path.endswith(".db"):
        return True
    if path.startswith("docs/screenshots/") and path.lower().endswith(IMAGE_SUFFIXES):
        return True
    if path.startswith("frontend/uploads/") and path.lower().endswith(IMAGE_SUFFIXES):
        return True
    if path not in tracked:
        return True
    return False


def sanitize(name: str) -> str:
    """把提交 type(模块) 清洗成合法目录名片段。"""
    cleaned = ILLEGAL_RE.sub("-", name)
    cleaned = cleaned.replace(" ", "-")
    cleaned = re.sub(r"-+", "-", cleaned).strip("-. ")
    return cleaned or "other"


def type_module(subject: str) -> str:
    """从 subject 提取 type-模块，非法字符替换为 -。"""
    match = TYPE_MODULE_RE.match(subject)
    return sanitize(f"{match.group(1)}-{match.group(2)}" if match else "other")


def read_commits() -> list[Commit]:
    """按时间升序读取全部提交及其 A/M/D 变更清单。"""
    raw = decode_utf8(
        git([
            "log", "--reverse", "--date=iso-strict",
            "--pretty=format:%H%x1f%an%x1f%ae%x1f%aI%x1f%s",
        ])
    )
    commits: list[Commit] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        fields = line.split("\x1f")
        if len(fields) != 5:
            raise RuntimeError(f"无法解析 git log 行：{line!r}")
        sha, author_name, author_email, iso, subject = fields
        hhmm = iso[11:16]
        hhmmss = iso[11:19].replace(":", "")
        commit = Commit(
            sha=sha,
            short7=sha[:7],
            author_name=author_name,
            author_email=author_email,
            iso=iso,
            day=iso[:10],
            hhmm=hhmm,
            hhmmss=hhmmss,
            subject=subject,
        )
        status_raw = decode_utf8(
            git(["diff-tree", "--root", "--no-commit-id", "--name-status", "-r", sha])
        )
        for status_line in status_raw.splitlines():
            if not status_line.strip():
                continue
            parts = status_line.split("\t", 1)
            if len(parts) != 2:
                continue
            commit.changes.append(Change(status=parts[0][:1], path=parts[1]))
        commits.append(commit)
    return commits


def boundary_overrides() -> dict[str, tuple[str, str, str]]:
    """返回 7 位短 hash → (阶段目录名, 归属依据, 备注)。"""
    rows = list(csv.reader(BOUNDARY_CSV.splitlines()))
    header = rows[0]
    result: dict[str, tuple[str, str, str]] = {}
    for row in rows[1:]:
        if not row or len(row) != len(header):
            continue
        item = dict(zip(header, row))
        result[item["提交短hash"]] = (
            item["建议归属"],
            "⚠ 待确认" if item["建议归属"].startswith("X_待确认") else "时段+线索命中",
            item["理由"],
        )
    return result


def assign_stages(
    commits: list[Commit],
    stages: list[Stage],
) -> dict[str, Stage]:
    """按 P0-P3 + 4 条边界裁定给每条提交归属阶段，返回全部阶段目录映射。"""
    by_code = {stage.code: stage for stage in stages}
    by_day: dict[str, list[Stage]] = defaultdict(list)
    for stage in stages:
        by_day[stage.day].append(stage)
    overrides = boundary_overrides()
    all_stages: dict[str, Stage] = {stage.dir_name: stage for stage in stages}

    for commit in commits:
        if commit.short7 in overrides:
            dir_name, basis, note = overrides[commit.short7]
            if dir_name not in all_stages:
                # P3 动态兜底目录：仅当确实出现时才创建
                pending = [
                    c for c in commits
                    if overrides.get(c.short7, ("", "", ""))[0] == dir_name
                ]
                start = min(c.hhmm for c in pending)
                all_stages[dir_name] = Stage(
                    day=commit.day,
                    code="X_待确认",
                    name="待确认",
                    start=start,
                    end=start,
                    plan_date="无",
                    types=(),
                    paths=(),
                    owners=(commit.author_name,),
                    is_x=True,
                    note="P3 兜底动态生成；不猜不并不丢",
                )
            commit.stage = all_stages[dir_name]
            commit.basis = basis
            commit.note = note
            commit.clue = False
            continue

        if commit.day in P0_DAYS:
            candidates = by_day[commit.day]
            if len(candidates) != 1:
                raise RuntimeError(f"P0 日 {commit.day} 阶段数不是 1：{len(candidates)}")
            commit.stage = candidates[0]
            commit.basis = "单阶段直通"
            commit.note = "P0 单阶段直通；计划日期仅作对照"
            commit.clue = clue_hit(candidates[0], commit)
            continue

        anchor = ANCHOR_RE.search(commit.subject)
        if anchor:
            code = f"D{int(anchor.group(1)):02d}"
            if code in by_code:
                commit.stage = by_code[code]
                commit.basis = "显式锚点"
                commit.note = "P1 显式锚点（记录/补记 D 编号）"
                commit.clue = clue_hit(by_code[code], commit)
                continue

        windows = [
            stage for stage in by_day[commit.day]
            if stage.start <= commit.hhmm <= stage.end
        ]
        if len(windows) == 1:
            commit.stage = windows[0]
            commit.basis = "时段+线索命中"
            commit.clue = clue_hit(windows[0], commit)
            commit.note = "" if commit.clue else "线索未直接命中；按 P2 时段窗裁定归属"
            continue

        dir_name = f"X_待确认_{commit.day}"
        if dir_name not in all_stages:
            all_stages[dir_name] = Stage(
                day=commit.day,
                code="X_待确认",
                name="待确认",
                start=commit.hhmm,
                end=commit.hhmm,
                plan_date="无",
                types=(),
                paths=(),
                owners=(commit.author_name,),
                is_x=True,
                note="P3 兜底动态生成；不猜不并不丢",
            )
        commit.stage = all_stages[dir_name]
        commit.basis = "⚠ 待确认"
        commit.clue = False
        commit.note = "P0-P2 均未命中；按 P3 单列待确认，不猜不并不丢"

    return all_stages


def clue_hit(stage: Stage, commit: Commit) -> bool:
    """type 或路径关键词是否至少命中一条。"""
    if any(commit.subject.startswith(prefix) for prefix in stage.types):
        return True
    for change in commit.changes:
        if any(keyword in change.path for keyword in stage.paths):
            return True
    return False


def plan_items(stage: Stage, actual_paths: set[str], scopes: dict[str, list[str]]) -> set[str]:
    """展开该阶段计划范围（花括号 + 目录按该阶段实际提交前缀展开）。"""
    expanded: set[str] = set()
    for raw in scopes.get(stage.code, []):
        for item in expand_braces(raw):
            item = item.strip()
            if not item:
                continue
            if item.endswith("/"):
                matches = {path for path in actual_paths if path.startswith(item)}
                expanded.update(matches if matches else {item})
            else:
                expanded.add(item)
    return expanded


def write_csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    """写 UTF-8 BOM 的 CSV（Excel 可直接打开）。"""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def build_person(
    member: tuple[str, str, int],
    commits: list[Commit],
    stage_map: dict[str, Stage],
    scopes: dict[str, list[str]],
    tracked: set[str],
) -> tuple[Path, dict[str, object]]:
    """为单个成员构建暂存目录并打成 ZIP，返回 (zip 路径, 自检统计)。"""
    name, email, expected_count = member
    own = [c for c in commits if c.author_email == email]
    if len(own) != expected_count:
        raise RuntimeError(f"{name} 提交数 {len(own)} != 预期 {expected_count}")

    by_stage: dict[str, list[Commit]] = defaultdict(list)
    for commit in own:
        by_stage[commit.stage.dir_name].append(commit)
    for stage_commits in by_stage.values():
        stage_commits.sort(key=lambda c: (c.iso, c.sha))

    stage_order = sorted(
        by_stage,
        key=lambda dir_name: (
            stage_map[dir_name].day,
            stage_map[dir_name].start,
            stage_map[dir_name].code,
        ),
    )

    staging = STAGING_ROOT / name
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    overview_rows: list[list[object]] = []
    order_rows: list[list[object]] = []
    compare_rows: list[list[object]] = []
    manifest_index: list[tuple[str, str, str]] = []  # (arcname, sha256, 提交短hash)
    total_commits = 0
    total_changes = 0
    total_bytes = 0
    total_files = 0
    total_pending = 0

    for order_no, dir_name in enumerate(stage_order, start=1):
        stage = stage_map[dir_name]
        stage_dir = staging / dir_name
        stage_dir.mkdir()
        stage_commits = by_stage[dir_name]
        actual_paths: set[str] = {
            change.path
            for commit in stage_commits
            for change in commit.changes
            if change.status in {"A", "M"}
        }
        planned = plan_items(stage, actual_paths, scopes)

        manifest_rows: list[list[object]] = []
        seq = 0
        stage_changes = Counter()
        stage_bytes = 0
        stage_files = 0
        stage_pending = 0

        for commit_index, commit in enumerate(stage_commits, start=1):
            commit.subdir = (
                f"{commit_index:02d}_{commit.short7}_{commit.hhmmss}_"
                f"{type_module(commit.subject)}"
            )
            for change in commit.changes:
                seq += 1
                stage_changes[change.status] += 1
                status_text = {"A": "新增", "M": "修改", "D": "删除"}.get(
                    change.status, change.status
                )
                if change.status == "D":
                    manifest_rows.append([
                        seq, commit.short7, commit.iso, commit.author_name,
                        commit.author_email, commit.subject, stage.code, dir_name,
                        commit.day, stage.plan_date, f"删除 {change.path}",
                        change.path, "（不落盘）", 0, "", commit.basis,
                        "计划外", (commit.note + "；删除项不落盘").strip("；"),
                    ])
                    continue

                if is_excluded(change.path, tracked):
                    change.dropped = True
                    manifest_rows.append([
                        seq, commit.short7, commit.iso, commit.author_name,
                        commit.author_email, commit.subject, stage.code, dir_name,
                        commit.day, stage.plan_date, status_text, change.path,
                        "（按口径排除）", 0, "", commit.basis, "计划外",
                        (commit.note + "；按归档口径排除").strip("；"),
                    ])
                    continue

                blob = git(["show", f"{commit.sha}:{change.path}"])
                change.blob = blob
                change.sha256 = hashlib.sha256(blob).hexdigest()
                change.size = len(blob)
                rel_path = f"{dir_name}/{commit.subdir}/{change.path}"
                target = stage_dir / commit.subdir / change.path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
                manifest_index.append((rel_path, change.sha256, commit.short7))
                actual_paths.add(change.path)
                stage_files += 1
                stage_bytes += change.size
                planned_flag = "计划内" if change.path in planned else "计划外"
                manifest_rows.append([
                    seq, commit.short7, commit.iso, commit.author_name,
                    commit.author_email, commit.subject, stage.code, dir_name,
                    commit.day, stage.plan_date, status_text, change.path,
                    rel_path, change.size, change.sha256, commit.basis,
                    planned_flag, commit.note,
                ])

        write_csv(
            stage_dir / "清单.csv",
            [
                "序号", "提交短hash", "提交时间", "作者姓名", "作者邮箱", "提交信息",
                "阶段", "阶段目录", "实际提交日", "计划日期", "变更类型",
                "仓库相对路径", "包内落盘路径", "字节数", "SHA-256", "归属依据",
                "计划该交", "备注",
            ],
            manifest_rows,
        )

        matched = planned & actual_paths
        missing = planned - actual_paths
        extra = actual_paths - planned
        for item in sorted(matched):
            compare_rows.append([dir_name, "计划内命中", item, "计划与实际均出现"])
        for item in sorted(missing):
            compare_rows.append([dir_name, "计划有实际未交", item, "计划列出但当日未提交"])
        for item in sorted(extra):
            compare_rows.append([dir_name, "实际交计划外", item, "实际提交但计划未列"])

        pending_here = sum(1 for c in stage_commits if c.basis == "⚠ 待确认")
        stage_pending += pending_here
        zip_files_here = stage_files + 1  # 清单.csv
        remark = stage.note
        if stage.is_x:
            remark = (remark + "；非 D 阶段，计划表未列").strip("；")
        if not all(c.clue or c.basis in {"单阶段直通", "⚠ 待确认"} for c in stage_commits):
            remark = (remark + "；存在线索未直接命中项，见清单备注").strip("；")

        overview_rows.append([
            name, email, dir_name, stage.code, stage.name, stage.day,
            stage.plan_date, len(stage_commits),
            f"A{stage_changes['A']}/M{stage_changes['M']}/D{stage_changes['D']}",
            len(actual_paths), len(planned), len(matched), len(extra),
            len(missing), pending_here, zip_files_here, stage_bytes, remark,
        ])
        order_rows.append([
            order_no, dir_name, stage.code, stage.name, stage.day,
            stage.plan_date, len(stage_commits), stage.start, stage.end,
        ])
        total_commits += len(stage_commits)
        total_changes += len(manifest_rows)
        total_bytes += stage_bytes
        total_files += zip_files_here
        total_pending += pending_here

    overview_rows.append([
        "合计", email, "—", "—", "—", "—", "—", total_commits,
        f"清单行数 {total_changes}", "—", sum(r[10] for r in overview_rows[:-1]),
        sum(r[11] for r in overview_rows[:-1]), sum(r[12] for r in overview_rows[:-1]),
        sum(r[13] for r in overview_rows[:-1]), total_pending, total_files,
        total_bytes, f"提交总数必须等于 {expected_count}",
    ])

    write_csv(
        staging / "00_总览.csv",
        [
            "成员姓名", "成员邮箱", "阶段目录名", "阶段编号", "阶段中文名",
            "实际提交日", "计划日期", "提交数", "变更次数(A/M/D)", "去重文件数",
            "计划该交条目数", "实际命中数", "计划外数", "计划未交数", "待确认条数",
            "ZIP内文件数", "字节合计", "备注",
        ],
        overview_rows,
    )
    write_csv(
        staging / "00_阶段顺序.csv",
        ["顺序", "阶段目录名", "阶段编号", "阶段中文名", "实际提交日", "计划日期",
         "提交数", "时段窗起", "时段窗止"],
        order_rows,
    )
    write_csv(
        staging / "对照.csv",
        ["阶段目录名", "类别", "条目", "备注"],
        compare_rows,
    )
    (staging / "00_归档口径.txt").write_text(
        "《按人 × D 阶段提交归档》口径说明\n"
        "==========================================\n"
        f"{ARCHIVE_NOTE}\n\n"
        "- 归人唯一依据：git commit 的 author（%an/%ae），见 docs/分工说明.md 第三节。\n"
        "- 目录名：目录码_实际提交日（author date，+08:00 自然日）。\n"
        "- 最小单位：一条提交；该提交全部变更文件一起放在同一个子目录，不拆散。\n"
        "- 文件内容：git show <hash>:<path>，即该次提交完成后的 blob（当时版本）。\n"
        "- 同一文件当日多次提交各留一份，不覆盖、不去重。\n"
        "- 计划日期来自 Git提交计划.md，只作对照，不参与分包。\n"
        "- 非 D 阶段（X_*）与 P3 待确认单列；Q1-Q10 裁定见 _mapping/ 下 4 份 CSV。\n"
        "- 清单/总览 CSV 为 UTF-8 BOM，Excel 可直接打开；ZIP 置 UTF-8 通用标志位。\n",
        encoding="utf-8",
    )

    zip_path = OUTPUT_ROOT / (
        f"二手交易平台_{name}_D阶段提交归档_20261119-20261129.zip"
    )
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(staging.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(staging).as_posix())

    return zip_path, {
        "name": name,
        "email": email,
        "commits": total_commits,
        "expected": expected_count,
        "changes": total_changes,
        "bytes": total_bytes,
        "stages": stage_order,
        "pending": total_pending,
        "manifest": manifest_index,
        "zip_files": len(manifest_index) + len(stage_order) + 4,
    }


def verify(
    stats: list[dict[str, object]],
    commits: list[Commit],
    tracked: set[str],
) -> list[str]:
    """逐项自检，返回检查结果文本列表。"""
    lines: list[str] = []
    all_hashes = [c.short7 for c in commits]
    author_by_hash = {c.short7: (c.author_name, c.author_email) for c in commits}
    pending_hashes = {c.short7 for c in commits if c.basis == "⚠ 待确认"}
    seen: list[str] = []
    for item in stats:
        zip_path = OUTPUT_ROOT / (
            f"二手交易平台_{item['name']}_D阶段提交归档_20261119-20261129.zip"
        )
        with zipfile.ZipFile(zip_path) as archive:
            names = archive.namelist()
            bad_flag = [
                info.filename for info in archive.infolist()
                if any(ord(ch) > 127 for ch in info.filename)
                and not (info.flag_bits & 0x800)
            ]
            lines.append(
                f"[{item['name']}] ZIP 可解压={archive.testzip() is None} "
                f"条目数={len(names)} 非ASCII未置UTF8标志={len(bad_flag)}"
            )
            manifest: list[tuple[str, str, str]] = item["manifest"]  # type: ignore[assignment]
            person_hashes: set[str] = set()
            subdirs: dict[str, set[str]] = defaultdict(set)
            for arcname, digest, short7 in manifest:
                payload = archive.read(arcname)
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise RuntimeError(f"blob 校验失败：{arcname}")
                parts = arcname.split("/", 2)
                if len(parts) != 3:
                    raise RuntimeError(f"包内路径层级异常：{arcname}")
                path = parts[2]
                if path not in tracked:
                    raise RuntimeError(f"包内路径不在 99 个入库路径内：{arcname}")
                if is_excluded(path, tracked):
                    raise RuntimeError(f"包内出现应排除路径：{arcname}")
                if short7 in pending_hashes and not parts[0].startswith("X_待确认_"):
                    raise RuntimeError(f"待确认条未落在 X_待确认_ 目录：{arcname}")
                expected_author = author_by_hash.get(short7)
                if expected_author != (item["name"], item["email"]):
                    raise RuntimeError(f"提交 author 与包成员不符：{arcname}")
                person_hashes.add(short7)
                subdirs[short7].add(f"{parts[0]}/{parts[1]}")
            misplaced = [h for h, dirs in subdirs.items() if len(dirs) != 1]
            if misplaced:
                raise RuntimeError(f"同一提交文件被拆到多个子目录：{misplaced}")
            seen.extend(sorted(person_hashes))
        lines.append(
            f"[{item['name']}] 提交数={item['commits']}/{item['expected']} "
            f"阶段数={len(item['stages'])} 待确认={item['pending']} "
            f"清单行数(变更次数)={item['changes']} ZIP内文件数={len(names)} "
            f"(预期 {item['zip_files']}) blob校验=全部一致 author/同目录/路径/排除项=通过"
        )
    counter = Counter(seen)
    duplicated = [h for h, n in counter.items() if n != 1]
    missing = sorted(set(all_hashes) - set(seen))
    lines.append(
        f"[全局] 74 条 hash 覆盖={len(set(seen))}/74 重复={len(duplicated)} "
        f"缺失={len(missing)} 合计={sum(s['commits'] for s in stats)}"
    )
    if duplicated or missing or sum(s["commits"] for s in stats) != 74:
        raise RuntimeError(f"提交覆盖异常：重复={duplicated} 缺失={missing}")
    days = {c.day for c in commits}
    lines.append(
        f"[全局] 自然日 {len(days)} 个 = 预期 9 个：{days == EXPECTED_DAYS}；"
        f"11-23/11-26 无提交={not ({'2026-11-23', '2026-11-26'} & days)}"
    )
    multi_days = {"2026-11-20", "2026-11-21", "2026-11-24", "2026-11-27", "2026-11-28"}
    stage_dirs = {d for s in stats for d in s["stages"]}  # type: ignore[misc]
    for day in sorted(multi_days):
        found = sorted({d for d in stage_dirs if d.endswith(day)})
        lines.append(f"[全局] 多阶段日 {day} 拆出 {len(found)} 个目录：{', '.join(found)}")
    lines.append(
        f"[全局] 待确认条 {len(pending_hashes)} 条，全部落在 X_待确认_ 目录："
        f"{all(any(d.startswith('X_待确认_') and d.endswith(c.day) for d in stage_dirs) for c in commits if c.basis == '⚠ 待确认')}"
    )
    return lines


def main() -> int:
    """主流程：映射落盘 → 读取提交 → 归 D → 打包 → 自检 → 清理暂存。"""
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    MAPPING_DIR.mkdir(parents=True, exist_ok=True)
    for filename, content in (
        ("01_阶段字典.csv", STAGE_DICT_CSV),
        ("02_归D决策优先级.csv", PRIORITY_CSV),
        ("03_四条边界提交归属.csv", BOUNDARY_CSV),
        ("04_计划日≠实际日对照.csv", PLAN_DATE_CSV),
    ):
        (MAPPING_DIR / filename).write_text(content, encoding="utf-8")
    shutil.copy2(Path(__file__).resolve(), MAPPING_DIR / "build_daily_archives.py")

    stages = parse_stage_dict()
    scopes = parse_plan_scopes()
    commits = read_commits()
    if len(commits) != 74:
        raise RuntimeError(f"提交数 {len(commits)} != 74")
    tracked = {change.path for commit in commits for change in commit.changes}
    stage_map = assign_stages(commits, stages)

    bases = Counter(c.basis for c in commits)
    stage_counts = Counter(c.stage.dir_name for c in commits)
    pending = [c for c in commits if c.basis == "⚠ 待确认"]
    clue_misses = [c for c in commits if not c.clue and c.basis == "时段+线索命中"]
    print(f"提交总数：{len(commits)}；入库路径：{len(tracked)}")
    print(f"归属依据分布：{dict(bases)}")
    print(f"16 时段窗计数：{[stage_counts[s.dir_name] for s in stages]}")
    print(f"待确认：{[(c.short7, c.day, c.hhmm, c.stage.dir_name) for c in pending]}")
    print(f"P2 中线索未直接命中：{len(clue_misses)} 条 -> "
          f"{[(c.short7, c.hhmm, c.stage.dir_name) for c in clue_misses]}")

    if STAGING_ROOT.exists():
        shutil.rmtree(STAGING_ROOT)
    STAGING_ROOT.mkdir(parents=True)

    stats: list[dict[str, object]] = []
    for member in MEMBERS:
        zip_path, stat = build_person(member, commits, stage_map, scopes, tracked)
        stats.append(stat)
        print(
            f"已生成：{zip_path.name} 大小={zip_path.stat().st_size} "
            f"提交={stat['commits']} 阶段={len(stat['stages'])}"
        )

    for line in verify(stats, commits, tracked):
        print(f"自检 | {line}")

    shutil.rmtree(STAGING_ROOT)
    print(f"暂存目录已清理：{STAGING_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
