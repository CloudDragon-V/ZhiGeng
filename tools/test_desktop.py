"""Run current Windows release checks with an isolated key prefix and offline Qt."""
import os
from pathlib import Path
import sys
import unittest
import uuid


RELEASE_TESTS = """
test_clean_article_v041 test_material_cleaning_v016 test_reading_cleanup_v035
test_article_content test_full_extract_v037 test_unlimited_sources_v033
test_inline_reading_v036 test_rss_hydration_v037 test_floating_collapse_v038
test_live_feed_v030 test_reading_sources_v032 test_refresh_batch_v029
test_source_expansion_v039 test_schedule test_history_v04
test_reading_performance_v029 test_ai_v04 test_content_quality_v015
test_reader_summary test_personal_reading_v041 test_feed_scroll_v013
test_engine_v013 test_public_sources_v028 test_ai_stream_v017
test_github_projects_v028 test_reading_themes_v019 test_schedule_ui_v040
test_schedule_network_v040 test_backend test_auto_translation_v037
test_digest_generation_v026 test_reading_policy_v022 test_topic_digest
test_manual_refresh_v031 test_translation_v034 test_desktop_instance
""".split()


def offline(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
        raise OSError("External network disabled for offline tests")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path[:0] = [str(root), str(root / "tests")]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.addaudithook(offline)
    from zhigeng import credentials
    credentials.PREFIX = "ZhiGeng-QA/" + uuid.uuid4().hex + "/"
    suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:] or RELEASE_TESTS)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
