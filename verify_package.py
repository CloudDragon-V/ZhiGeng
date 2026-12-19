"""Verify the frozen app with Python absent from PATH, then archive its exact files."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import zipfile
import argparse
import sys
from zhigeng import __version__
from zhigeng.store import DEFAULT_SOURCES, EXPANDED_SOURCES, READING_SOURCES
from release_archive import archive_release, DEFAULT_RELEASE_ROOT

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("--dist-path", default="dist")
parser.add_argument("--release-root", type=Path, default=DEFAULT_RELEASE_ROOT)
args = parser.parse_args()
folder = root / args.dist_path / "ZhiGeng"
exe = folder / "ZhiGeng.exe"
out = root / "artifacts"
out.mkdir(exist_ok=True)
smoke_path = out / f"packaged-smoke-{__version__}.json"
env = os.environ.copy()
windows = Path(os.environ["SystemRoot"])
env["PATH"] = os.pathsep.join((str(windows / "System32"),str(windows)))
for key in ("PYTHONPATH", "PYTHONHOME", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM"):
    env.pop(key, None)
with tempfile.TemporaryDirectory(prefix="zhigeng-empty-cwd-") as cwd:
    process = subprocess.run([str(exe), "--smoke", "--smoke-output", str(smoke_path)], cwd=cwd, env=env, timeout=45, capture_output=True)
assert process.returncode == 0, f"Frozen smoke failed: {process.returncode}"
smoke = json.loads(smoke_path.read_text(encoding="utf-8"))
assert smoke["result"] == "ok" and smoke["frozen"] is True
assert smoke["version"] == __version__
assert smoke["independent_sort_and_fetch"] and smoke["direct_ai_settings"] and smoke["arrival_order"] == ["arrival-0", "arrival-1"]
assert smoke["english_default_sources"] == 4
assert smoke["english_original_first_without_quality_banner"] is True
assert smoke["dictionary_controls_removed"] is True
assert smoke["rss_full_story_translation"] is True
assert smoke["floating_collapse"] is True
assert smoke["complete_feed_characters"] > 24000
assert smoke["github_and_source_filters"] and smoke["new_public_sources"] + smoke["reading_sources"] == len(DEFAULT_SOURCES) - 13
assert smoke["reading_sources"] == len(READING_SOURCES) > 0
assert smoke["added_sources"] == len(EXPANDED_SOURCES) > 0
assert smoke["no_repeated_schedule"] is True
assert smoke["brief_source_switch"] is True
assert smoke["personal_impact_details"] is True
assert (folder / "_internal/assets/reading_sources.json").read_bytes() == (root / "assets/reading_sources.json").read_bytes()
assert (folder / "_internal/assets/public_sources.json").read_bytes() == (root / "android/assets/public_sources.json").read_bytes()
assert smoke["one_time_history_cleanup_verified"] is True
assert smoke["schedule"] == ["08:00", "20:00"] and smoke["sources"] == len(DEFAULT_SOURCES)
assert smoke["default_brief_count"] == 10
assert smoke["qt_platform"] == "windows"
assert "LXGW WenKai GB Screen" in smoke["bundled_font_families"]
assert smoke["reading_font"] == "LXGW WenKai GB Screen"
assert smoke["feed_metrics"]["fully_visible"] >= 5, "Packaged reading view did not fit five complete articles"
assert smoke["feed_metrics"]["fit_five"] is True
assert all(smoke["focused_reading"].values())
assert smoke["auxiliary_controls_reachable"] is True
assert smoke["independent_web_verification_removed"] is True
assert smoke["reading_theme_default"] == "desk"
assert [entry["id"] for entry in smoke["reading_theme_checks"]] == ["desk", "sky", "stars", "plain"]
assert all(entry["persisted"] and entry["five_cards"] for entry in smoke["reading_theme_checks"])
assert smoke["quiet_button_feedback"] is True
assert smoke["refresh_spinner_moved_and_stopped"] is True
assert smoke["cached_appraisal_style_guard"] is True
assert smoke["recommendations_removed"] is True
assert smoke["legacy_recommendation_cache_preserved"] is True
for key in ("inline_comments_card_and_reader", "inline_five_distinct_ai_opinions", "inline_attributed_public_comments",
            "short_original_unchanged", "translation_below_excerpt", "selection_copy_and_sapi_available", "long_source_uses_ai_summary", "comments_open_cache_only",
            "comments_content_specific_headings", "reader_comments_independent_panel", "reader_comments_wheel_isolated"):
    assert smoke[key] is True, key
assert smoke["comment_buttons_show_actual_count"] == 6
assert smoke["reader_wheel_next_at_bottom"] is True
assert smoke["reader_wheel_previous_at_top"] is True
assert smoke["reader_wheel_burst_protected"] is True
assert smoke["shared_context_pages"] == [0, 1, 2, 3]
assert smoke["context_refresh_first"] is True
assert smoke["context_refresh_busy_guard"] is True
assert smoke["credential_fields"] == ["deepseek", "openai"]
assert not any("知乎" in name or "作者" in name for name in smoke["navigation"])
assert smoke["isolated_credentials"] is True
assert smoke["whole_card_reading"] == {"compact_surface": True, "newspaper_summary": True}
assert smoke["inline_reading"] == {"body_in_feed": True, "floating_selection": True, "title_translation_menu": True}
assert smoke["stable_read_order"] is True and smoke["local_shuffle"] is True
assert smoke["incomplete_content_filtered"] is True
assert smoke["clean_source_material"] is True
assert smoke["source_fold_and_regenerate_control"] is True
assert smoke["topic_digest_capable"] is True
assert smoke["reader_context_menu"] == [
    {"text": "返回列表", "enabled": True},
    {"text": "上一篇", "enabled": False},
    {"text": "下一篇", "enabled": True},
]
subprocess.run([sys.executable, str(root / "tools" / "verify_tray_launch.py"), "--exe", str(exe)], check=True, timeout=90)
files = [p for p in folder.rglob("*") if p.is_file()]
fonts = folder / "_internal" / "assets" / "fonts"
for module in ("QtTextToSpeech.pyd", "Qt6TextToSpeech.dll", "Qt6Multimedia.dll", "plugins/texttospeech/qtexttospeech_sapi.dll"):
    assert (folder / "_internal" / "PySide6" / module).is_file(), module
assert (fonts / "LXGWWenKaiGBScreen.ttf").stat().st_size == 26037854
assert hashlib.sha256((fonts / "LXGWWenKaiGBScreen.ttf").read_bytes()).hexdigest() == "23ec023913e1851925eb94462c4b0ccd1d78bb89533745aaa8cc682ccd339dc0"
assert "SIL Open Font License" in (fonts / "LXGWWenKai-OFL.txt").read_text(encoding="utf-8")
assert not any(p.name.startswith("SourceHan") for p in fonts.iterdir())
assert not any(p.suffix in (".sqlite3", ".log", ".env") for p in files)
assert not any("webengine" in p.name.lower() for p in files), "Removed browser runtime is still bundled"
archive = out / f"ZhiGeng-{__version__}-Windows-x64.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zip:
    for path in files:
        zip.write(path, str(Path("ZhiGeng") / path.relative_to(folder)))
with zipfile.ZipFile(archive) as zip:
    assert zip.testzip() is None
    assert "ZhiGeng/ZhiGeng.exe" in zip.namelist()
with archive.open("rb") as archive_file:
    archive_hash = hashlib.file_digest(archive_file, "sha256").hexdigest()
report = {
    "smoke": smoke, "system_python_on_path": False, "empty_working_directory": True,
    "archive": str(archive), "archive_bytes": archive.stat().st_size,
    "file_count": len(files), "archive_integrity": "ok",
    "sha256": archive_hash,
    "physical_second_pc_tested": False,
}
report["release_archive"] = str(archive_release(archive, __version__, report, args.release_root))
release_folder = Path(report["release_archive"]).parent
if (folder / "使用说明.txt").exists():
    shutil.copy2(folder / "使用说明.txt", release_folder / "使用说明.txt")
verification = root / f"VERIFICATION-{__version__}.md"
if not verification.exists():
    verification = root / f"VERIFICATION-{__version__.rsplit('.', 1)[0]}.md"
if verification.exists():
    shutil.copy2(verification, release_folder / "更新与验证说明.md")
(out / f"package-verification-{__version__}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
