from __future__ import annotations

import unittest

from app.ui_text import btn, code, divider, escape_md, kv, notice, screen_title


class UITextTests(unittest.TestCase):
    def test_escape_md_escapes_common_markdown_chars(self) -> None:
        value = "task_name*(demo)[1]`x`"
        escaped = escape_md(value)
        self.assertIn("\\_", escaped)
        self.assertIn("\\*", escaped)
        self.assertIn("\\(", escaped)
        self.assertIn("\\[", escaped)
        self.assertIn("\\`", escaped)

    def test_notice_renders_heading_and_details(self) -> None:
        text = notice("success", "Task dibuat", [kv("Task", "my_task", code_style=True)])
        self.assertIn("✅", text)
        self.assertIn("**Task dibuat**", text)
        self.assertIn(code("my_task"), text)

    def test_screen_title_renders_icon_and_bold_title(self) -> None:
        rendered = screen_title("🏠", "Dashboard")
        self.assertEqual(rendered, "🏠 **Dashboard**")

    def test_compact_ui_helpers(self) -> None:
        self.assertEqual(divider(3), "━━━")
        self.assertEqual(btn("run", "Run"), "🚀 Run")


if __name__ == "__main__":
    unittest.main()
