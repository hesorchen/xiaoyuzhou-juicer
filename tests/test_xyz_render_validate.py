import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


xyz_render = load("xyz_render")
xyz_validate = load("xyz_validate")
install_skill = load("install_skill")


META = {
    "title": "42: Test Episode",
    "podcast": "Test Pod",
    "url": "https://example.test/episode/abc",
    "duration_sec": 600,
    "duration_hms": "00:10:00",
    "pub_date": "2026-07-15T00:00:00Z",
    "stats": {"play_count": 100, "favorite_count": 5, "comment_count": 2, "podcast_subscriptions": 1000},
    "snapshot": {"age_hours": 4.0},
    "chapters": [{"ts": "00:30", "title": "Opening"}, {"ts": "05:00", "title": "Second"}],
}


class RenderValidateTest(unittest.TestCase):
    def test_full_scaffold_uses_exact_title_and_official_chapters(self):
        output = xyz_render.render_scaffold(META, "full")
        self.assertTrue(output.startswith("# 42: Test Episode\n"))
        self.assertIn("### 1. Opening（00:30–05:00）", output)
        self.assertIn("### 2. Second（05:00–00:10:00）", output)
        self.assertIn("| 00:30 | Opening |", output)
        self.assertNotIn("mermaid", output)

    def test_full_scaffold_section_order_matches_validator(self):
        output = xyz_render.render_scaffold(META, "full")
        positions = xyz_validate.section_positions(output, xyz_validate.FULL_SECTIONS)
        self.assertNotIn(-1, positions)
        self.assertEqual(positions, sorted(positions))

    def test_quick_scaffold_is_short(self):
        output = xyz_render.render_scaffold(META, "quick")
        self.assertIn("## 🗂️ 章节目录", output)
        self.assertNotIn("## 👤 嘉宾介绍", output)

    def test_episode_number_patterns(self):
        cases = {
            "当 AI 研发下一代 AI，人类研究员还剩下什么？|S10E36": "S10E36",
            "140. 对姚顺宇的4小时访谈": "140",
            "No.56 招聘岗位编得快": "No.56",
            "端侧AI正在迎来历史性拐点？｜E12": "E12",
            "没有期号的标题": "",
        }
        for title, expected in cases.items():
            self.assertEqual(xyz_render.episode_number(title), expected, title)

    def test_default_topic_drops_episode_and_keeps_first_clause(self):
        cases = {
            "当 AI 研发下一代 AI，人类研究员还剩下什么？|S10E36": "当 AI 研发下一代 AI",
            "E260｜黄仁勋归来之际，深聊英伟达": "黄仁勋归来之际",
            "158.【2026年复盘】和沈驿康聊，黄仁勋、xAI内幕": "【2026年复盘】和沈驿康聊",
            "没有期号的标题": "没有期号的标题",
        }
        for title, expected in cases.items():
            self.assertEqual(xyz_render.default_topic(title), expected, title)
        context = xyz_render.filename_context(
            {"title": "当 AI 研发下一代 AI，人类研究员还剩下什么？|S10E36", "podcast": "Pod",
             "pub_date": "2026-11-18T00:00:00Z"}, None)
        self.assertEqual(context["topic"], "当-AI-研发下一代-AI")
        self.assertEqual(context["episode"], "S10E36")

    def test_detect_history_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "learning" / "podcasts"
            target.mkdir(parents=True)
            (target / "a-摘要.md").write_text("# a", encoding="utf-8")
            self.assertEqual(xyz_render.detect_history_dir(root), target)

    def test_validator_rejects_wrong_title_and_timestamp(self):
        text = xyz_render.render_scaffold(META, "full")
        text = text.replace("# 42: Test Episode", "# Wrong", 1) + "\n- 越界 [11:00]\n"
        errors, _ = xyz_validate.validate(text, META, mode="full")
        self.assertTrue(any("H1" in error for error in errors))
        self.assertTrue(any("超出节目时长" in error for error in errors))

    def test_validator_accepts_generated_full_scaffold_with_warning(self):
        text = xyz_render.render_scaffold(META, "full")
        errors, warnings = xyz_validate.validate(text, META, mode="full")
        self.assertEqual(errors, [])
        self.assertTrue(any("TODO" in warning for warning in warnings))

    def test_validator_checks_quote_timestamp_against_segments(self):
        segments = [
            {"text": "开场寒暄", "startMs": 0},
            {"text": "所以它并不会降低对算力的需求，只会增加。", "startMs": 120000},
            {"text": "后面的内容", "startMs": 150000},
        ]
        base = xyz_render.render_scaffold(META, "full")
        good = base.replace("## 💡", "> 所以它并不会降低对算力的需求，只会增加。 [00:02:05]\n\n## 💡", 1)
        bad = base.replace("## 💡", "> 所以它并不会降低对算力的需求，只会增加。 [00:08:00]\n\n## 💡", 1)
        errors, _ = xyz_validate.validate(good, META, mode="full", segments=segments)
        self.assertFalse(any("引文时间戳" in error for error in errors))
        errors, _ = xyz_validate.validate(bad, META, mode="full", segments=segments)
        self.assertTrue(any("引文时间戳" in error for error in errors))

    def test_installer_syncs_runtime_without_touching_token(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            token = target / "config" / "token.txt"
            token.parent.mkdir(parents=True)
            token.write_text("secret", encoding="utf-8")
            install_skill.install(target)
            self.assertEqual(install_skill.drift(target), [])
            self.assertEqual(token.read_text(encoding="utf-8"), "secret")


if __name__ == "__main__":
    unittest.main()
