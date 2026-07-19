from pathlib import Path

import support_system
from support_system.config import get_settings


def test_version():
    assert support_system.__version__


def test_settings_defaults():
    s = get_settings()
    assert s.live is False
    assert s.model == "claude-opus-4-8"
    assert isinstance(s.docs_dir, Path)
    assert 0 < s.confidence_escalation_threshold < 1


def test_settings_overrides():
    s = get_settings(live=True, retrieval_top_k=7)
    assert s.live is True
    assert s.retrieval_top_k == 7
