"""video integrity audit and repair helpers"""

import os

from appsettings.src.config import AppConfig
from common.src.env_settings import EnvironmentSettings
from common.src.es_connect import ElasticWrap, IndexPaginate
from common.src.urlparser import ParsedURLType
from download.src.queue import PendingList
from download.src.thumbnails import ThumbManager, ThumbValidator
from video.src.analyze import AnalyzeService
from video.src.constants import VideoTypeEnum
from video.src.transcribe import TranscribeService


def has_complete_ai_summary(source: dict) -> bool:
    """AI summary is complete only when text and parsed segments both exist"""
    ai_summary = source.get("ai_summary")
    if not ai_summary:
        return False

    summary = (ai_summary.get("summary") or "").strip()
    summary_segments = ai_summary.get("summary_segments")
    return bool(summary) and isinstance(summary_segments, list) and len(summary_segments) > 0


def needs_ai_backfill(source: dict) -> bool:
    """missing or incomplete AI summary should be repaired"""
    return not has_complete_ai_summary(source)


class VideoIntegrityAuditor:
    """self-check and repair downloaded video metadata"""

    def __init__(self, task=None):
        self.task = task
        self.config = AppConfig().config
        self.media_dir = EnvironmentSettings.MEDIA_DIR
        self.model_size = self.config.get("ai", {}).get("whisper_model", "base")
        self.ai_enabled = self.config.get("ai", {}).get("enable_transcribe", False)

    def run(self) -> dict:
        """audit active videos and repair what is safely recoverable"""
        self._notify(["Integrity audit: validating cached thumbnails..."])
        try:
            ThumbValidator(task=self.task).validate()
        except Exception as err:  # pylint: disable=broad-except
            self._notify(
                [
                    "Integrity audit: thumbnail validation failed, continuing.",
                    str(err),
                ]
            )
            print(f"integrity thumbnail validation error: {err}")

        videos = self._get_active_videos()
        total = len(videos)
        counters = {
            "checked": total,
            "missing_media": 0,
            "queued_redownload": 0,
            "missing_transcript": 0,
            "repaired_transcript": 0,
            "missing_ai": 0,
            "repaired_ai": 0,
            "skipped_ai": 0,
        }
        redownload: list[ParsedURLType] = []

        for idx, video in enumerate(videos, start=1):
            if self.task and self.task.is_stopped():
                break

            youtube_id = video["youtube_id"]
            title = video.get("title", youtube_id)
            self._notify(
                [
                    f"Integrity audit: {idx}/{total}",
                    f"Checking: {title[:80]}",
                ],
                progress=idx / total if total else 1,
            )

            self._repair_video_thumb(video)

            media_url = video.get("media_url", "")
            media_path = os.path.join(self.media_dir, media_url) if media_url else ""
            media_exists = bool(media_url) and os.path.exists(media_path)

            if not media_exists:
                counters["missing_media"] += 1
                redownload.append(
                    {
                        "type": "video",
                        "url": youtube_id,
                        "vid_type": VideoTypeEnum(video.get("vid_type", VideoTypeEnum.UNKNOWN.value)),
                    }
                )
                continue

            transcript_exists = self._transcript_exists(media_path)
            if not transcript_exists:
                counters["missing_transcript"] += 1

            needs_ai = self.ai_enabled and needs_ai_backfill(video)
            if needs_ai:
                counters["missing_ai"] += 1

            if not transcript_exists or needs_ai:
                transcript_segments = self._transcribe_video(youtube_id, media_path)
                if transcript_segments:
                    if not transcript_exists:
                        counters["repaired_transcript"] += 1

                    if needs_ai:
                        if self._repair_ai_summary(youtube_id, transcript_segments):
                            counters["repaired_ai"] += 1
                        else:
                            counters["skipped_ai"] += 1
                elif needs_ai:
                    counters["skipped_ai"] += 1

        if redownload:
            counters["queued_redownload"] = PendingList(
                youtube_ids=redownload,
                task=self.task,
                auto_start=self.config["subscriptions"].get("auto_start", False),
                force=True,
            ).parse_url_list(status="pending")

        self._notify(
            [
                "Integrity audit completed.",
                f"checked={counters['checked']}, missing_media={counters['missing_media']}, queued_redownload={counters['queued_redownload']}",
                f"missing_transcript={counters['missing_transcript']}, repaired_transcript={counters['repaired_transcript']}",
                f"missing_ai={counters['missing_ai']}, repaired_ai={counters['repaired_ai']}, skipped_ai={counters['skipped_ai']}",
            ],
            progress=1,
        )
        return counters

    def _get_active_videos(self) -> list[dict]:
        data = {
            "query": {"term": {"active": {"value": True}}},
            "_source": [
                "youtube_id",
                "title",
                "vid_type",
                "vid_thumb_url",
                "media_url",
                "ai_summary",
            ],
        }
        return IndexPaginate("ta_video", data, size=200).get_results()

    def _repair_video_thumb(self, video: dict) -> None:
        thumb_url = video.get("vid_thumb_url")
        youtube_id = video["youtube_id"]
        if not thumb_url:
            return

        ThumbManager(youtube_id).download_video_thumb(thumb_url, skip_existing=True)

    @staticmethod
    def _transcript_exists(media_path: str) -> bool:
        base, _ = os.path.splitext(media_path)
        return os.path.exists(f"{base}_语音转文字.txt")

    def _transcribe_video(self, youtube_id: str, media_path: str) -> list[dict]:
        try:
            return TranscribeService(youtube_id, media_path, self.model_size).run()
        except Exception as err:  # pylint: disable=broad-except
            print(f"{youtube_id}: integrity transcribe error: {err}")
            return []

    def _repair_ai_summary(self, youtube_id: str, segments: list[dict]) -> bool:
        if not segments:
            return False
        try:
            ai_result = AnalyzeService(youtube_id, segments, self.config).run()
        except Exception as err:  # pylint: disable=broad-except
            print(f"{youtube_id}: integrity AI analysis error: {err}")
            return False

        if not has_complete_ai_summary({"ai_summary": ai_result}):
            print(f"{youtube_id}: integrity AI result incomplete, skip update")
            return False

        ElasticWrap(f"ta_video/_update/{youtube_id}").post(data={"doc": {"ai_summary": ai_result}})
        return True

    def _notify(self, lines: list[str], progress: float | int | bool = False) -> None:
        if not self.task:
            return

        self.task.send_progress(lines, progress=progress)
