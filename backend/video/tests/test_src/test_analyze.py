"""tests for AnalyzeService helper functions"""

from video.src.analyze import AnalyzeService, _timestamp_to_seconds


def test_timestamp_to_seconds_zero():
    """00:00 → 0.0"""
    assert _timestamp_to_seconds("00:00") == 0.0


def test_timestamp_to_seconds_minutes():
    """01:23 → 83"""
    assert _timestamp_to_seconds("01:23") == 83


def test_timestamp_to_seconds_large():
    """62:03 → 3723"""
    assert _timestamp_to_seconds("62:03") == 3723


def test_parse_response_extracts_segments():
    """parse_response finds [MM:SS] prefixed lines"""
    text = (
        "[00:00] 这是开头内容，介绍了主题。\n"
        "[01:30] 第二段讨论了具体细节。\n"
        "[05:00] 最后是总结部分。\n"
    )
    service = AnalyzeService("test_id", [], {})
    segments = service._parse_response(text)
    assert len(segments) == 3
    assert segments[0]["timestamp"] == "00:00"
    assert segments[0]["seconds"] == 0.0
    assert "开头" in segments[0]["text"]
    assert segments[1]["timestamp"] == "01:30"
    assert segments[1]["seconds"] == 90
    assert segments[2]["timestamp"] == "05:00"


def test_parse_response_extracts_segments_from_time_ranges():
    """parse_response accepts [MM:SS-MM:SS] style markers"""
    text = (
        "[00:00-00:06] 第一段内容。\n"
        "[00:06-00:23] 第二段内容。\n"
        "[01:15-01:27] 第三段内容。\n"
    )
    service = AnalyzeService("test_id", [], {})
    segments = service._parse_response(text)
    assert len(segments) == 3
    assert segments[0]["timestamp"] == "00:00"
    assert segments[0]["seconds"] == 0.0
    assert "第一段" in segments[0]["text"]
    assert segments[1]["timestamp"] == "00:06"
    assert segments[1]["seconds"] == 6.0
    assert segments[2]["timestamp"] == "01:15"
    assert segments[2]["seconds"] == 75.0


def test_parse_response_empty_text():
    """returns empty list on empty input"""
    service = AnalyzeService("test_id", [], {})
    segments = service._parse_response("")
    assert segments == []


def test_parse_response_no_timestamps():
    """returns empty list when AI response has no [MM:SS] markers"""
    service = AnalyzeService("test_id", [], {})
    segments = service._parse_response("这是一段没有时间戳的普通文字。")
    assert segments == []


def test_build_prompt_contains_segments():
    """prompt includes all segment timestamps and text"""
    segments = [
        {"timestamp": "00:10", "seconds": 10.0, "text": "Hello world"},
        {"timestamp": "01:00", "seconds": 60.0, "text": "Second part"},
    ]
    service = AnalyzeService("test_id", segments, {})
    prompt = service._build_prompt()
    assert "[00:10]" in prompt
    assert "Hello world" in prompt
    assert "[01:00]" in prompt
    assert "Second part" in prompt


def test_run_returns_empty_on_no_segments():
    """run() returns empty dict when no segments provided"""
    service = AnalyzeService("test_id", [], {})
    result = service.run()
    assert result == {}
