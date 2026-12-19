#!/usr/bin/env python3
"""应用配置路径解析测试（源码态 / 冻结态）。"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_ROOT, "code"),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import app_paths  # noqa: E402


class AppPathsTests(unittest.TestCase):
    def test_source_mode_uses_code_config(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            path = app_paths.config_path()
        self.assertEqual(
            os.path.abspath(path),
            os.path.abspath(os.path.join(_ROOT, "code", "config.json")),
        )

    def test_env_override(self):
        with mock.patch.dict(os.environ, {app_paths.ENV_CONFIG_PATH: "/tmp/custom-config.json"}):
            self.assertEqual(app_paths.config_path(), "/tmp/custom-config.json")

    def test_frozen_mode_seeds_user_config_from_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            meipass = os.path.join(tmp, "MEIPASS")
            os.makedirs(os.path.join(meipass, "code"))
            bundled = os.path.join(meipass, "code", "config.json")
            with open(bundled, "w", encoding="utf-8") as fh:
                json.dump({"ocr_enabled": True}, fh)
            user_dir = os.path.join(tmp, "UserSupport", "票易合")
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", meipass, create=True), \
                    mock.patch.object(app_paths, "user_config_dir", return_value=user_dir), \
                    mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(app_paths.ENV_CONFIG_PATH, None)
                path = app_paths.config_path()
                self.assertEqual(path, os.path.join(user_dir, "config.json"))
                self.assertTrue(os.path.isfile(path))
                with open(path, "r", encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh), {"ocr_enabled": True})

                # 已有用户配置时不得被随包默认配置覆盖
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"ocr_enabled": False}, fh)
                self.assertEqual(app_paths.config_path(), path)
                with open(path, "r", encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh), {"ocr_enabled": False})


if __name__ == "__main__":
    unittest.main()
