"""
functionality:
- send transcript segments to AI via LangChain
- use OpenRouter (or OpenAI-compatible) API
- return timestamped summary segments
"""

import re
from datetime import datetime


class AnalyzeService:
    """handle AI-powered content analysis using LangChain"""

    SYSTEM_PROMPT = (
        "你是一个专业的视频内容分析助手。"
        "你将收到一段带时间戳的视频转录文本，格式为 [MM:SS] 文字。\n"
        "请生成一个详细的内容总结，要求：\n"
        "1. 按照视频内容的自然段落分段总结\n"
        "2. 每段开头必须标注该段对应的时间戳，格式严格为 [MM:SS]\n"
        "3. 总结要简洁精准，突出每段的核心要点\n"
        "4. 使用简体中文输出\n"
        "5. 不要重复转录原文，用自己的话总结"
    )

    def __init__(self, youtube_id: str, segments: list[dict], config: dict):
        self.youtube_id = youtube_id
        self.segments = segments
        self.config = config

    def run(self) -> dict:
        """
        Main entry point.
        Returns:
            {
                "summary": str,
                "summary_segments": [{"timestamp": str, "seconds": float, "text": str}, ...],
                "ai_model": str,
                "created": int,
            }
        """
        if not self.segments:
            print(f"{self.youtube_id}: no segments to analyze, skip")
            return {}

        ai_config = self.config.get("ai", {})
        model = ai_config.get("ai_model", "google/gemini-2.5-flash-preview")

        print(f"{self.youtube_id}: AI analyze with model={model}")
        prompt = self._build_prompt()

        try:
            response_text = self._call_ai(prompt, ai_config)
        except Exception as err:  # pylint: disable=broad-except
            print(f"{self.youtube_id}: AI analysis failed: {err}")
            return {}

        summary_segments = self._parse_response(response_text)
        full_summary = response_text.strip()

        result = {
            "summary": full_summary,
            "summary_segments": summary_segments,
            "ai_model": model,
            "created": int(datetime.now().timestamp()),
        }
        print(
            f"{self.youtube_id}: AI analysis done, "
            f"{len(summary_segments)} summary segments"
        )
        return result

    # ------------------------------------------------------------------
    # private helpers
    # ------------------------------------------------------------------

    def _build_prompt(self) -> str:
        """build transcript prompt from segments"""
        lines = []
        for seg in self.segments:
            lines.append(f"[{seg['timestamp']}] {seg['text']}")
        transcript = "\n".join(lines)
        return f"以下是视频的转录文本：\n\n{transcript}\n\n请按要求生成内容总结："

    @staticmethod
    def _call_ai(prompt: str, ai_config: dict) -> str:
        """call OpenRouter (or OpenAI-compatible) via LangChain"""
        # lazy imports to avoid loading at Django startup
        from langchain_openai import ChatOpenAI  # type: ignore
        from langchain_core.messages import HumanMessage, SystemMessage  # type: ignore

        api_key = ai_config.get("openrouter_api_key", "")
        base_url = ai_config.get(
            "openrouter_base_url", "https://openrouter.ai/api/v1"
        )
        model = ai_config.get("ai_model", "google/gemini-2.5-flash-preview")

        if not api_key:
            raise ValueError("openrouter_api_key is not configured")

        llm = ChatOpenAI(
            model=model,
            api_key=api_key,
            base_url=base_url,
            temperature=0.3,
        )

        messages = [
            SystemMessage(content=AnalyzeService.SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return response.content

    @staticmethod
    def _parse_response(text: str) -> list[dict]:
        """
        Parse AI response into segment list.
        Looks for lines starting with [MM:SS] or [MM:SS-MM:SS] pattern.
        """
        segments = []
        # match [MM:SS] or [MM:SS-MM:SS] at beginning of a line
        pattern = re.compile(
            r"^\[(\d{1,2}:\d{2})(?:-\d{1,2}:\d{2})?\]\s*(.*)",
            re.MULTILINE,
        )
        matches = list(pattern.finditer(text))

        for i, match in enumerate(matches):
            ts_str = match.group(1)  # "MM:SS"
            # collect all text until next timestamp
            if i + 1 < len(matches):
                seg_text = text[match.start():matches[i + 1].start()].strip()
            else:
                seg_text = text[match.start():].strip()

            # strip the leading [MM:SS] from seg_text
            seg_text = re.sub(
                r"^\[\d{1,2}:\d{2}(?:-\d{1,2}:\d{2})?\]\s*",
                "",
                seg_text,
            ).strip()

            segments.append(
                {
                    "timestamp": ts_str,
                    "seconds": _timestamp_to_seconds(ts_str),
                    "text": seg_text,
                }
            )

        return segments


def _timestamp_to_seconds(ts: str) -> float:
    """convert MM:SS string to float seconds"""
    parts = ts.split(":")
    if len(parts) == 2:
        return int(parts[0]) * 60 + int(parts[1])
    return 0.0
