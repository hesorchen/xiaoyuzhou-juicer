#!/usr/bin/env python3
"""Validate a generated Xiaoyuzhou summary against deterministic source files."""

import argparse
import json
import re
from pathlib import Path

FULL_SECTIONS = [
    "内容概要", "要不要听", "章节目录", "嘉宾介绍", "分章笔记",
    "原话摘录", "可以借鉴的地方", "提到的人和项目", "存疑和待核实", "评论区",
]
QUICK_SECTIONS = ["内容概要", "要不要听", "章节目录", "存疑和待核实"]
QUOTE_SECTIONS = ("分章笔记", "原话摘录")
TIMESTAMP_SLACK_SEC = 3


def timestamp_seconds(value):
    parts = [int(part) for part in value.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def normalize(value):
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", value).lower()


def fuzzy_quote_match(quote, transcript):
    quote = normalize(quote)
    transcript = normalize(transcript)
    if len(quote) < 10:
        return True
    if quote[:12] in transcript:
        return True
    width = 4
    shingles = {quote[i:i + width] for i in range(len(quote) - width + 1)}
    if not shingles:
        return True
    hits = sum(shingle in transcript for shingle in shingles)
    return hits / len(shingles) >= 0.65


def comment_authors(comments):
    names = set()

    def collect(comment):
        names.add((comment.get("author") or {}).get("nickname", ""))
        for reply in comment.get("replies") or []:
            collect(reply)

    for comment in comments.get("comments", []):
        collect(comment)
    return names


def section_positions(text, expected):
    positions = []
    for name in expected:
        match = re.search(rf"^##[^\n]*{re.escape(name)}", text, re.M)
        positions.append(match.start() if match else -1)
    return positions


def section_body(text, name):
    match = re.search(rf"^##[^#\n]*{re.escape(name)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1) if match else ""


def quote_timestamp_matches(quote, stamp, segments):
    """引文开头能在某段逐字稿里找到，且该段起止时间覆盖引文时间戳，才算对得上。
    返回 None 表示引文在逐字稿里找不到（交给模糊匹配去报警告）。"""
    key = normalize(quote)[:12]
    if len(key) < 6:
        return True
    target = timestamp_seconds(stamp)
    found = False
    for index, segment in enumerate(segments):
        if key not in normalize(segment.get("text", "")):
            continue
        found = True
        start = segment.get("startMs", 0) / 1000
        end = segments[index + 1].get("startMs", 0) / 1000 if index + 1 < len(segments) else start
        if start - TIMESTAMP_SLACK_SEC <= target <= max(end, start) + TIMESTAMP_SLACK_SEC:
            return True
    return False if found else None


def validate(summary_text, meta, transcript_text="", comments=None, mode="full", segments=None):
    errors, warnings = [], []
    first = summary_text.splitlines()[0] if summary_text.splitlines() else ""
    if first != f"# {meta.get('title', '')}":
        errors.append("H1 与 meta.json 的 title 不完全一致")

    expected = FULL_SECTIONS if mode in ("full", "deep") else QUICK_SECTIONS
    positions = section_positions(summary_text, expected)
    missing = [name for name, position in zip(expected, positions) if position < 0]
    if missing:
        errors.append("缺少章节：" + "、".join(missing))
    present = [position for position in positions if position >= 0]
    if present != sorted(present):
        errors.append("摘要章节顺序不符合 Skill 规范")

    duration = int(meta.get("duration_sec") or 0)
    for value in re.findall(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]", summary_text):
        if duration and timestamp_seconds(value) > duration + 2:
            errors.append(f"时间戳超出节目时长：[{value}]")

    stats = meta.get("stats") or {}
    decision_match = re.search(r"^\| 热度 \|(.+)$", summary_text, re.M)
    if decision_match:
        decision = decision_match.group(1)
        for key, label in (("play_count", "播放"), ("favorite_count", "收藏"), ("comment_count", "评论")):
            value = stats.get(key)
            if value is not None and str(value) not in decision:
                errors.append(f"「要不要听」热度缺少原始{label}数 {value}")

    if "TODO" in summary_text:
        warnings.append("摘要仍包含 TODO 占位符")

    quote_text = "\n".join(section_body(summary_text, name) for name in QUOTE_SECTIONS)
    quote_re = r"^>\s*[“\"]?(.{12,}?)[”\"]?\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]"
    for quote, stamp in re.findall(quote_re, quote_text, re.M):
        if transcript_text and not fuzzy_quote_match(quote, transcript_text):
            warnings.append(f"引文未在逐字稿中直接匹配：{quote[:24]}…（可能做了 ASR 订正）")
        if segments and quote_timestamp_matches(quote, stamp, segments) is False:
            errors.append(f"引文时间戳与逐字稿不符：[{stamp}] {quote[:24]}…")

    if comments:
        source_names = comment_authors(comments)
        section = section_body(summary_text, "评论区")
        if section:
            mentioned = set(re.findall(r"^>.*——([^（\n]+)(?:（|\n)", section, re.M))
            cleaned = {re.sub(r"[［\[].*?[］\]]", "", name).strip() for name in mentioned}
            unknown = sorted(name for name in cleaned if name and name not in source_names)
            if unknown:
                warnings.append("评论区出现未在首屏源数据中找到的昵称：" + "、".join(unknown))

    return errors, warnings


def main():
    parser = argparse.ArgumentParser(description="校验摘要与抓取源的一致性")
    parser.add_argument("summary")
    parser.add_argument("--meta", required=True)
    parser.add_argument("--transcript", help="transcript.md；同目录有 transcript.json 时一并核对引文时间戳")
    parser.add_argument("--comments")
    parser.add_argument("--mode", choices=("quick", "full", "deep"), default="full")
    args = parser.parse_args()

    summary = Path(args.summary).read_text(encoding="utf-8")
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
    transcript = Path(args.transcript).read_text(encoding="utf-8") if args.transcript else ""
    segments = None
    if args.transcript:
        segments_path = Path(args.transcript).with_name("transcript.json")
        if segments_path.exists():
            segments = json.loads(segments_path.read_text(encoding="utf-8"))
    comments = json.loads(Path(args.comments).read_text(encoding="utf-8")) if args.comments else None
    errors, warnings = validate(summary, meta, transcript, comments, args.mode, segments)
    for warning in warnings:
        print(f"WARN: {warning}")
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        raise SystemExit(1)
    print(f"✓ 校验通过（{len(warnings)} 条警告）")


if __name__ == "__main__":
    main()
