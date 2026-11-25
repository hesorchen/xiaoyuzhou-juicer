#!/usr/bin/env python3
"""Generate deterministic summary scaffolds and archive paths from fetch cache."""

import argparse
import configparser
import datetime as dt
import json
import os
import re
import shutil
from pathlib import Path

MODES = ("quick", "full", "transcript", "deep")


def cache_root():
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "xiaoyuzhou-juicer"


def safe_name(value, limit=80):
    value = re.sub(r"[\\/:*?\"<>|\s]+", "-", str(value or "")).strip("-.")
    return value[:limit] or "untitled"


def without_md(value):
    return value[:-3] if value.lower().endswith(".md") else value


def stamp_seconds(value):
    parts = [int(x) for x in value.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def fmt_minutes(seconds):
    seconds = int(seconds or 0)
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    return f"{hours} 小时 {minutes} 分钟" if hours else f"{minutes} 分钟"


def load_archive_config(path):
    config = configparser.ConfigParser()
    if path and Path(path).exists():
        config.read(path, encoding="utf-8")
    return config["archive"] if config.has_section("archive") else {}


def detect_history_dir(root):
    root = Path(root).expanduser()
    candidates = {}
    if not root.exists():
        return None
    for path in root.rglob("*-摘要.md"):
        candidates[path.parent] = candidates.get(path.parent, 0) + 1
    if not candidates:
        return None
    return max(candidates, key=lambda p: (candidates[p], str(p)))


def resolve_archive_dir(args, config):
    if args.archive_dir:
        return Path(args.archive_dir).expanduser()
    configured = config.get("dir") if config else None
    if configured:
        return Path(os.path.expandvars(configured)).expanduser()
    if args.history_root:
        return detect_history_dir(args.history_root)
    return None


def episode_number(title):
    """从原标题里取期号：S10E36 / 开头的 140. / E260｜ / No.56 / 结尾的 |E12。取不到返回空串。"""
    match = re.search(r"S\d+E\d+", title, re.I)
    if match:
        return match.group(0).upper()
    match = re.match(r"\s*([A-Za-z]*\.?\s*\d+[:：.]?)", title)
    if match:
        return safe_name(match.group(1), 20)
    match = re.search(r"[|｜]\s*([A-Za-z]*\.?\d+)\s*$", title)
    if match:
        return safe_name(match.group(1), 20)
    return ""


def default_topic(title):
    """没传 --topic 时的文件名主题：去掉期号，取第一个分句，避免期号重复、文件名过长。"""
    text = re.sub(r"S\d+E\d+", "", title, flags=re.I)
    text = re.sub(r"^\s*[A-Za-z]*\.?\s*\d+[:：.]?", "", text)
    text = re.sub(r"[|｜]\s*[A-Za-z]*\.?\d+\s*$", "", text)
    text = text.strip(" |｜-·—")
    first = re.split(r"[，,：:？?！!｜|]", text)[0].strip()
    return first or text or title


def filename_context(meta, topic):
    pub = (meta.get("pub_date") or "")[:10] or dt.date.today().isoformat()
    title = meta.get("title") or "untitled"
    return {
        "date": pub,
        "podcast": safe_name(meta.get("podcast"), 30),
        "episode": episode_number(title),
        "title": safe_name(title, 80),
        "topic": safe_name(topic or default_topic(title), 30),
    }


RATING = "<!-- TODO：⭐⭐⭐ 必听 / ⭐⭐ 选听 / ⭐ 可跳 -->"


def chapter_table(meta):
    """章节目录表：时间 | 章节 | 建议 | 讲了什么。普通 Markdown 表格，任何查看器都能渲染。"""
    chapters = meta.get("chapters") or []
    lines = ["| 时间 | 章节 | 建议 | 讲了什么 |", "|------|------|------|----------|"]
    if not chapters:
        lines.append("| <!-- TODO：shownotes 没有带时间戳的章节，按逐字稿话题自行划分 --> | | | |")
        return "\n".join(lines)
    for chapter in chapters:
        title = chapter.get("title", "").replace("|", "／")
        lines.append(f"| {chapter.get('ts', '')} | {title} | {RATING} | <!-- TODO：一句话 --> |")
    return "\n".join(lines)


def chapter_scaffold(meta):
    chapters = meta.get("chapters") or []
    lines = []
    if not chapters:
        return "<!-- TODO：按章节目录表的划分写分章笔记，每章 3–5 条要点，句末带 [HH:MM:SS]。 -->\n"
    for index, chapter in enumerate(chapters):
        start = chapter.get("ts", "00:00")
        end = chapters[index + 1].get("ts") if index + 1 < len(chapters) else meta.get("duration_hms", "结束")
        lines.extend([
            f"### {index + 1}. {chapter.get('title', '')}（{start}–{end}）· {RATING}",
            "",
            f"- <!-- TODO：3–5 条要点，句末标 [HH:MM:SS]；时间范围 {start}–{end}。 -->",
            "",
        ])
    return "\n".join(lines)


def render_scaffold(meta, mode="full", comments_text=""):
    stats = meta.get("stats") or {}
    snapshot = meta.get("snapshot") or {}
    subscriptions = stats.get("podcast_subscriptions")
    subs = f"{subscriptions / 10000:.1f} 万" if subscriptions else "未知"
    age = snapshot.get("age_hours")
    age_note = f"；发布约 {age:.0f} 小时后抓取" if isinstance(age, (int, float)) else ""
    source_line = (
        f"> {meta.get('podcast') or ''} · {(meta.get('pub_date') or '')[:10]} · "
        f"{fmt_minutes(meta.get('duration_sec'))} · [小宇宙]({meta.get('url') or ''})"
    )
    heat_line = (
        f"| 热度 | 播放 {stats.get('play_count')} · 收藏 {stats.get('favorite_count')} · "
        f"评论 {stats.get('comment_count')}（节目订阅 {subs}{age_note}） |"
    )
    header = [
        f"# {meta.get('title', '')}", "",
        source_line,
        ">",
        "> <!-- TODO：一句转写说明＋本文订正过的转写错误（错 → 对）。 -->", "",
        "## 📌 内容概要", "", "<!-- TODO：一段话：嘉宾是谁、主线、最具体的信息。 -->", "",
    ]
    if mode == "transcript":
        return "\n".join(header + ["<!-- transcript 模式只归档逐字稿；无需生成摘要。 -->", ""])
    decision = [
        "## 🎧 要不要听", "",
        "| 项目 | 情况 |", "|------|------|",
        f"| 时长 | {fmt_minutes(meta.get('duration_sec'))}；<!-- TODO：正片起点、倍速、时间不够听哪几章 --> |",
        heat_line,
        "| 评论区 | <!-- TODO：条数、整体态度 --> |", "| 适合谁 | <!-- TODO --> |",
        "| 结论 | <!-- TODO：✅ 值得听 / ➖ 可跳过 ＋理由 --> |", "",
        "## 🗂️ 章节目录", "", chapter_table(meta), "",
    ]
    if mode == "quick":
        return "\n".join(header + decision + [
            "## ⚠️ 存疑和待核实", "", "<!-- TODO -->", "",
        ])
    body = decision + [
        "## 👤 嘉宾介绍", "", "<!-- TODO：联网查到的履历，每条带来源链接；与节目内容分开写。 -->", "",
        "## 📝 分章笔记", "", chapter_scaffold(meta),
        "## 💬 原话摘录", "", "<!-- TODO：10–20 条嘉宾原话，保留转写原文，带 [HH:MM:SS]。 -->", "",
        "## 💡 可以借鉴的地方", "", "<!-- TODO：3–5 条可以直接用的做法或判断，句末带时间戳。 -->", "",
        "## 🔗 提到的人和项目", "", "| 类型 | 名称 | 在节目里怎么提到 | 时间 |",
        "|------|------|------------------|------|", "| <!-- TODO --> | | | |", "",
        "## ⚠️ 存疑和待核实", "", "<!-- TODO：分清事实、嘉宾判断、主播转述与编者推断。 -->", "",
        "## 🗣️ 评论区", "",
        "<!-- TODO：概况一句；节目里的观点 | 评论区的反应 对照表（✅ 认同 / 🔥 有争议 / ❌ 质疑 / ➖ 没人讨论）；"
        "热门原话 > 👍N　原话　——昵称（属地）。 -->", "",
    ]
    if comments_text:
        body.extend(["<!-- 评论源材料（完成后删除本注释块）", comments_text, "-->", ""])
    if mode == "deep":
        body.extend(["> deep 模式：摘要完成后再生成技术精读 HTML。", ""])
    return "\n".join(header + body)


def main():
    parser = argparse.ArgumentParser(description="生成确定性的摘要骨架并按配置归档")
    parser.add_argument("eid")
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--cache-dir", default=str(cache_root()))
    parser.add_argument("--output")
    parser.add_argument("--archive", action="store_true")
    parser.add_argument("--archive-dir")
    parser.add_argument("--history-root", help="未配置目录时，从该目录下的历史 *-摘要.md 检测归档位置")
    parser.add_argument("--config", default="config/archive.ini")
    parser.add_argument("--topic")
    args = parser.parse_args()

    episode_dir = Path(args.cache_dir).expanduser() / args.eid
    with open(episode_dir / "meta.json", encoding="utf-8") as f:
        meta = json.load(f)
    comments_path = episode_dir / "comments.md"
    comments = comments_path.read_text(encoding="utf-8") if comments_path.exists() else ""
    scaffold = render_scaffold(meta, args.mode, comments)
    output = Path(args.output) if args.output else episode_dir / "summary-scaffold.md"
    output.write_text(scaffold, encoding="utf-8")
    print(f"✓ 摘要骨架 → {output}")

    if not args.archive:
        return
    config = load_archive_config(args.config)
    archive_dir = resolve_archive_dir(args, config)
    if archive_dir is None:
        raise SystemExit("未找到归档目录：传 --archive-dir、配置 archive.ini，或传 --history-root")
    archive_dir.mkdir(parents=True, exist_ok=True)
    context = filename_context(meta, args.topic)
    default_pattern = "{date}-{podcast}-{episode}-{topic}-{kind}"
    pattern = config.get("filename_pattern", default_pattern) if config else default_pattern
    if args.mode != "transcript":
        summary_name = safe_name(without_md(pattern.format(**context, kind="摘要")), 180) + ".md"
        shutil.copy2(output, archive_dir / summary_name)
        print(f"✓ 摘要归档 → {archive_dir / summary_name}")
    transcript = episode_dir / "transcript.md"
    if transcript.exists():
        transcript_name = safe_name(without_md(pattern.format(**context, kind="逐字稿")), 180) + ".md"
        shutil.copy2(transcript, archive_dir / transcript_name)
        print(f"✓ 逐字稿归档 → {archive_dir / transcript_name}")


if __name__ == "__main__":
    main()
