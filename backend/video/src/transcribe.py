"""
functionality:
- extract audio from video file using ffmpeg
- transcribe audio using openai-whisper
- convert traditional to simplified Chinese using OpenCC
- write timestamped transcript to txt file
"""

import os
import subprocess
import tempfile
from datetime import datetime

from common.src.env_settings import EnvironmentSettings


class TranscribeService:
    """handle speech-to-text transcription for a single video"""

    MEDIA_DIR = EnvironmentSettings.MEDIA_DIR

    def __init__(self, youtube_id: str, media_path: str, model_size: str = "base"):
        self.youtube_id = youtube_id
        self.media_path = media_path
        self.model_size = model_size
        self._audio_tmp: str | None = None

    def run(self) -> list[dict]:
        """
        Main entry point.
        Returns list of segments:
            [{"timestamp": "MM:SS", "seconds": float, "text": str}, ...]
        Also writes *_语音转文字.txt next to the mp4.
        """
        print(f"{self.youtube_id}: start transcription with model={self.model_size}")
        audio_path = self._extract_audio()
        try:
            segments = self._transcribe(audio_path)
        finally:
            if os.path.exists(audio_path):
                os.remove(audio_path)

        self._write_txt(segments)
        print(f"{self.youtube_id}: transcription done, {len(segments)} segments")
        return segments

    # ------------------------------------------------------------------
    # private helpers
    # ------------------------------------------------------------------

    def _extract_audio(self) -> str:
        """extract mono 16k wav from video using ffmpeg, returns tmp path"""
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        os.close(tmp_fd)

        cmd = [
            "ffmpeg",
            "-y",
            "-i", self.media_path,
            "-vn",              # no video
            "-ac", "1",         # mono
            "-ar", "16000",     # 16 kHz – optimal for Whisper
            "-f", "wav",
            tmp_path,
        ]
        print(f"{self.youtube_id}: ffmpeg extract audio -> {tmp_path}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(
                f"{self.youtube_id}: ffmpeg failed: {result.stderr[-500:]}"
            )
        return tmp_path

    def _transcribe(self, audio_path: str) -> list[dict]:
        """run whisper and return normalised segment list"""
        # lazy import to avoid loading torch at module level
        import whisper  # type: ignore

        model = whisper.load_model(self.model_size)
        result = model.transcribe(audio_path, word_timestamps=False)

        segments = []
        for seg in result.get("segments", []):
            text = seg["text"].strip()
            if not text:
                continue
            text = self._convert_simplified(text)
            segments.append(
                {
                    "timestamp": self._format_timestamp(seg["start"]),
                    "seconds": round(float(seg["start"]), 2),
                    "text": text,
                }
            )
        return segments

    @staticmethod
    def _convert_simplified(text: str) -> str:
        """convert traditional Chinese to simplified using OpenCC"""
        try:
            import opencc  # type: ignore

            converter = opencc.OpenCC("t2s")
            return converter.convert(text)
        except ImportError:
            return text

    def _write_txt(self, segments: list[dict]) -> None:
        """write [MM:SS] text lines next to the mp4"""
        base, _ = os.path.splitext(self.media_path)
        txt_path = f"{base}_语音转文字.txt"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [f"# 语音转文字 - {self.youtube_id} - {now_str}\n"]
        for seg in segments:
            lines.append(f"[{seg['timestamp']}] {seg['text']}\n")

        with open(txt_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        print(f"{self.youtube_id}: wrote transcript to {txt_path}")

    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        """convert float seconds to MM:SS string"""
        total = int(seconds)
        mm = total // 60
        ss = total % 60
        return f"{mm:02d}:{ss:02d}"
