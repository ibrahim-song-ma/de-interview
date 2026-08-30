#!/usr/bin/env python3
"""从题库目录生成单文件 HTML 面试官手册（纯题库，原则/规范见 spec 文档）。

用法: .venv/bin/python scripts/generate_page.py
输入: question-bank/*.md（一题一文件）
输出: interview-questions.html
"""
import re
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
QB_DIR = ROOT / "question-bank"
OUT = ROOT / "interview-questions.html"

DIM_NAMES = {
    "SQL": "高难度 SQL 编写",
    "TUNE": "SQL 调优",
    "ENG": "底层引擎排查",
    "MET": "指标与指标层设计",
    "API": "Data API 设计",
    "ETL": "ETL 关键技术",
    "PY": "Python 工程能力",
}

# 题干之后的面试官专属内容（候选人不可见，默认折叠）
INTERVIEWER_SECTIONS = ("参考答案", "评分细则", "追问线索", "典型错误")


def md_to_html(text: str) -> str:
    return markdown.markdown(
        text, extensions=["fenced_code", "tables", "sane_lists", "nl2br"]
    )


def split_question_body(body: str) -> tuple[str, str]:
    """把题目正文切成：场景与题干（候选人可见）+ 面试官内容（默认折叠）。"""
    # 匹配 **参考答案**、**参考答案（排查路径）** 等变体
    marker = re.search(r"^\*\*参考答案", body, flags=re.M)
    if not marker:
        return body, ""
    return body[: marker.start()], body[marker.start():]


def parse_questions(qb_dir: Path) -> list[dict]:
    """从 question-bank/ 目录解析题目文件（一题一文件，标题为 # 级），返回结构化题目列表。"""
    questions = []
    for f in sorted(qb_dir.glob("*.md")):
        header, _, body = f.read_text(encoding="utf-8").partition("\n")
        header = header.lstrip("# ").strip()
        qid = header.split()[0].strip()
        dim = qid.split("-")[0]

        def field(name):
            m = re.search(rf"^- {name}：(.+)$", body, flags=re.M)
            return m.group(1).strip() if m else ""

        # 先提取元信息再剥离（否则徽章为空）
        meta = {
            "difficulty": field("难度"),
            "level": field("适用级别"),
            "dialect": field("适用方言"),
            "time": field("预计用时"),
        }
        # 去掉正文开头的元信息列表（已用徽章展示，避免重复）
        body = re.sub(
            r"^- (?:难度|适用级别|适用方言|考察点|预计用时)：.*\n?(?:\n)?",
            "",
            body,
            flags=re.M,
        ).lstrip("\n")

        stem_md, interviewer_md = split_question_body(body)
        questions.append(
            {
                "id": qid,
                "title": header.strip(),
                "dim": dim,
                "dim_name": DIM_NAMES.get(dim, dim),
                **meta,
                "stem_html": md_to_html(stem_md),
                "interviewer_html": md_to_html(interviewer_md),
            }
        )
    return questions


def render_question(q: dict) -> str:
    badges = []
    for cls, val in [
        ("diff", q["difficulty"]),
        ("level", q["level"]),
        ("dialect", q["dialect"]),
        ("time", q["time"]),
    ]:
        if val:
            badges.append(f'<span class="badge {cls}">{val}</span>')
    interviewer = ""
    if q["interviewer_html"]:
        interviewer = f"""
      <details class="interviewer">
        <summary>🔒 面试官内容（参考答案 / 评分细则 / 追问 / 典型错误）——对候选人隐藏</summary>
        <div class="interviewer-body">{q['interviewer_html']}</div>
      </details>"""
    return f"""
    <article class="question" data-dim="{q['dim']}" data-diff="{q['difficulty']}" id="{q['id']}">
      <h3>{q['title']}</h3>
      <div class="badges">{''.join(badges)}</div>
      <div class="stem">{q['stem_html']}</div>
      {interviewer}
    </article>"""


def main() -> int:
    questions = parse_questions(QB_DIR)
    if not questions:
        print("ERROR: question-bank/ 中未解析到任何题目", file=sys.stderr)
        return 1

    # 按维度分组
    dims: dict[str, list[dict]] = {}
    for q in questions:
        dims.setdefault(q["dim"], []).append(q)

    nav_items = []
    body_parts = []
    # 按 DIM_NAMES 定义的顺序（SQL → TUNE → ENG → MET → API → ETL）展示维度
    for dim in [d for d in DIM_NAMES if d in dims] + [d for d in dims if d not in DIM_NAMES]:
        qs = dims[dim]
        name = DIM_NAMES.get(dim, dim)
        nav_items.append(f'<li><a href="#sec-{dim}">{dim} · {name}（{len(qs)} 题）</a></li>')
        cards = "\n".join(render_question(q) for q in qs)
        body_parts.append(f'<section class="dim" id="sec-{dim}"><h2>{dim} · {name}</h2>{cards}</section>')

    html = TEMPLATE.replace("__NAV__", "\n".join(nav_items)).replace(
        "__BODY__", "\n".join(body_parts)
    ).replace("__COUNT__", str(len(questions)))
    OUT.write_text(html, encoding="utf-8")
    print(f"OK: {OUT}（{len(questions)} 道题）")
    return 0


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>DE 面试题库 · 面试官手册</title>
<style>
  :root { --accent:#2563eb; --bg:#f8fafc; --card:#fff; --border:#e2e8f0; --warn:#b45309; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,"PingFang SC","Segoe UI",sans-serif; background:var(--bg); color:#1e293b; }
  .layout { display:flex; max-width:1280px; margin:0 auto; }
  nav { width:260px; flex-shrink:0; position:sticky; top:0; height:100vh; overflow-y:auto;
        padding:24px 16px; border-right:1px solid var(--border); background:var(--card); }
  nav h1 { font-size:17px; margin:0 0 4px; }
  nav .sub { font-size:12px; color:#64748b; margin-bottom:16px; }
  nav ul { list-style:none; padding:0; margin:0; }
  nav li { margin:6px 0; }
  nav a { color:#334155; text-decoration:none; font-size:14px; }
  nav a:hover { color:var(--accent); }
  main { flex:1; padding:24px 32px; min-width:0; }
  .filters { position:sticky; top:0; background:var(--bg); padding:10px 0; z-index:10;
             border-bottom:1px solid var(--border); margin-bottom:16px; font-size:14px; }
  .filters button { margin:2px 4px 2px 0; padding:4px 12px; border:1px solid var(--border);
                    border-radius:999px; background:#fff; cursor:pointer; font-size:13px; }
  .filters button.active { background:var(--accent); color:#fff; border-color:var(--accent); }
  section.dim > h2 { font-size:20px; border-bottom:2px solid var(--accent); padding-bottom:6px; margin-top:36px; }
  .question { background:var(--card); border:1px solid var(--border); border-radius:10px;
              padding:20px 24px; margin:16px 0; }
  .question h3 { margin:0 0 8px; font-size:17px; }
  .badges { margin-bottom:12px; }
  .badge { display:inline-block; font-size:12px; padding:2px 10px; border-radius:999px; margin-right:6px; }
  .badge.diff { background:#fee2e2; color:#b91c1c; }
  .badge.level { background:#dbeafe; color:#1d4ed8; }
  .badge.dialect { background:#dcfce7; color:#15803d; }
  .badge.time { background:#f1f5f9; color:#475569; }
  details.interviewer { margin-top:16px; border:1px dashed var(--warn); border-radius:8px; background:#fffbeb; }
  details.interviewer > summary { cursor:pointer; padding:10px 14px; font-size:13px; color:var(--warn); font-weight:600; }
  .interviewer-body { padding:0 18px 14px; }
  pre { background:#0f172a; color:#e2e8f0; padding:14px; border-radius:8px; overflow-x:auto; font-size:13px; }
  code { font-family:"SF Mono",Menlo,monospace; }
  p code, li code { background:#f1f5f9; padding:1px 5px; border-radius:4px; font-size:13px; }
  pre code { background:none; padding:0; }
  table { border-collapse:collapse; margin:12px 0; font-size:14px; }
  th, td { border:1px solid var(--border); padding:6px 12px; text-align:left; }
  th { background:#f1f5f9; }
  section.appendix { margin-top:40px; }
  section.appendix h2 { font-size:19px; border-bottom:1px solid var(--border); padding-bottom:6px; }
  @media (max-width:900px) { nav { display:none; } main { padding:16px; } }
  @media print { nav, .filters { display:none; } details.interviewer { display:block; } }
</style>
</head>
<body>
<div class="layout">
  <nav>
    <h1>DE 面试题库</h1>
    <div class="sub">面试官手册 · 共 __COUNT__ 道题 · 答案默认折叠<br>评分原则与组卷规范见 docs/superpowers/specs/</div>
    <ul>__NAV__</ul>
  </nav>
  <main>
    <div class="filters">
      难度筛选：
      <button data-f="" class="active">全部</button>
      <button data-f="L1">L1</button>
      <button data-f="L2">L2</button>
      <button data-f="L3">L3</button>
      <span style="margin-left:16px">
        <button onclick="document.querySelectorAll('details.interviewer').forEach(d=>d.open=true)">展开全部答案</button>
        <button onclick="document.querySelectorAll('details.interviewer').forEach(d=>d.open=false)">收起全部答案</button>
      </span>
    </div>
    __BODY__
  </main>
</div>
<script>
document.querySelectorAll('.filters button[data-f]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.filters button[data-f]').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const f = btn.dataset.f;
    document.querySelectorAll('.question').forEach(q => {
      q.style.display = (!f || q.dataset.diff.includes(f)) ? '' : 'none';
    });
  });
});
</script>
</body>
</html>
"""

if __name__ == "__main__":
    sys.exit(main())
