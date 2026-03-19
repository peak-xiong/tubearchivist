"""tests for TranscribeService helper functions"""

from video.src.transcribe import TranscribeService


def test_format_timestamp_zero():
    """00:00 for zero seconds"""
    result = TranscribeService._format_timestamp(0.0)
    assert result == "00:00"


def test_format_timestamp_seconds_only():
    """only seconds, no full minutes"""
    result = TranscribeService._format_timestamp(45.7)
    assert result == "00:45"


def test_format_timestamp_minutes_and_seconds():
    """combined minutes and seconds"""
    result = TranscribeService._format_timestamp(83.5)
    assert result == "01:23"


def test_format_timestamp_large_value():
    """large video timestamp"""
    result = TranscribeService._format_timestamp(3723.0)
    assert result == "62:03"


def test_format_timestamp_returns_string():
    """always returns string"""
    result = TranscribeService._format_timestamp(10.0)
    assert isinstance(result, str)


def test_convert_simplified_passthrough_when_not_installed(monkeypatch):
    """gracefully returns original text if opencc not installed"""
    import builtins
    real_import = builtins.__import__

    def mock_import(name, *args, **kwargs):
        if name == "opencc":
            raise ImportError("no opencc")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", mock_import)
    text = "測試文字"
    result = TranscribeService._convert_simplified(text)
    assert result == text
