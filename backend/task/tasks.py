"""
Functionality:
- collect tasks
- handle task callbacks
- handle task notifications
- handle task locking
"""

from appsettings.src.backup import ElasticBackup
from appsettings.src.config import ReleaseVersion
from appsettings.src.filesystem import Scanner
from appsettings.src.index_setup import ElasticIndexWrap
from appsettings.src.manual import ImportFolderScanner
from appsettings.src.reindex import Reindex, ReindexManual, ReindexPopulate
from celery import Task, shared_task
from celery.exceptions import Retry
from channel.src.index import YoutubeChannel
from common.src.ta_redis import RedisArchivist
from common.src.urlparser import ParsedURLType, Parser
from download.src.queue import PendingList
from download.src.subscriptions import SubscriptionHandler, SubscriptionScanner
from download.src.thumbnails import ThumbValidator
from download.src.yt_dlp_handler import VideoDownloader
from task.src.integrity import (
    VideoIntegrityAuditor,
    has_complete_ai_summary,
    needs_ai_backfill,
)
from task.src.notify import Notifications
from task.src.task_config import TASK_CONFIG
from task.src.task_manager import TaskManager
from video.src.meta_embed import MetadataEmbed


class BaseTask(Task):
    """base class to inherit each class from"""

    # pylint: disable=abstract-method

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """callback for task failure"""
        print(f"{task_id} Failed callback")
        message, key = self._build_message(level="error")
        message.update({"messages": [f"Task failed: {exc}"]})
        RedisArchivist().set_message(key, message, expire=20)

    def on_success(self, retval, task_id, args, kwargs):
        """callback task completed"""
        print(f"{task_id} success callback")
        message, key = self._build_message()
        message.update({"messages": ["Task completed"]})
        RedisArchivist().set_message(key, message, expire=5)

    def before_start(self, task_id, args, kwargs):
        """callback before initiating task"""
        print(f"{self.name} create callback")
        message, key = self._build_message()
        message.update({"messages": ["New task received."]})
        RedisArchivist().set_message(key, message)

    def after_return(self, status, retval, task_id, args, kwargs, einfo):
        """callback after task returns"""
        print(f"{task_id} return callback")
        task_title = TASK_CONFIG.get(self.name).get("title")
        Notifications(self.name).send(task_id, task_title)

    def send_progress(
        self, message_lines, progress=False, title=False, level="info"
    ):
        """send progress message"""
        message, key = self._build_message(level=level)
        message.update(
            {
                "messages": message_lines,
                "progress": progress,
            }
        )
        if title:
            message["title"] = title

        RedisArchivist().set_message(key, message)

    def _build_message(self, level="info"):
        """build message dict"""
        task_id = self.request.id
        message = TASK_CONFIG.get(self.name).copy()
        message.update({"level": level, "id": task_id})
        task_result = TaskManager().get_task(task_id)
        if task_result:
            command = task_result.get("command", None)
            message.update({"command": command})

        key = f"message:{message.get('group')}:{task_id.split('-')[0]}"
        return message, key

    def is_stopped(self):
        """check if task is stopped"""
        return TaskManager().is_stopped(self.request.id)


@shared_task(name="update_subscribed", bind=True, base=BaseTask)
def update_subscribed(self):
    """look for missing videos, optionally download, then audit completeness"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] rescan already running")
        self.send_progress(["Rescan already in progress."])
        return None

    manager.init(self)
    handler = SubscriptionScanner(task=self)
    added = handler.scan()
    auto_start = handler.auto_start
    if added:
        if auto_start:
            self.send_progress(
                ["Scan complete. Starting download queue with integrity audit..."]
            )
            download_pending.delay(auto_only=True, integrity_audit=True)
        else:
            self.send_progress(["Scan complete. Scheduling integrity audit..."])
            audit_video_integrity.delay()
    else:
        self.send_progress(
            ["No new subscription videos found. Scheduling integrity audit..."]
        )
        audit_video_integrity.delay()

    if added:
        return f"Found {added} videos to add to the queue."

    return None


@shared_task(
    name="download_pending",
    bind=True,
    base=BaseTask,
    max_retries=3,
    default_retry_delay=10,
)
def download_pending(self, auto_only=False, integrity_audit=False):
    """download latest pending videos"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] download queue already running")
        self.send_progress(["Download Queue is already running."])
        return None

    manager.init(self)
    try:
        downloader = VideoDownloader(task=self)
        downloaded, failed = downloader.run_queue(auto_only=auto_only)

        if failed:
            print(f"[task][{self.name}] Videos failed, retry.")
            self.send_progress(["Videos failed, retry."])
            raise self.retry()

    except Retry as exc:
        raise exc

    if integrity_audit:
        self.send_progress(
            ["Download queue complete. Scheduling integrity audit..."]
        )
        audit_video_integrity.delay()

    if downloaded:
        return f"downloaded {downloaded} video(s)."

    return None


@shared_task(name="extract_download", bind=True, base=BaseTask)
def extrac_dl(
    self,
    youtube_ids: str | list[ParsedURLType],
    auto_start: bool = False,
    flat: bool = False,
    force: bool = False,
    status: str = "pending",
) -> str | None:
    """parse list passed and add to pending"""
    TaskManager().init(self)
    if isinstance(youtube_ids, str):
        to_add = Parser(youtube_ids).parse()
    else:
        to_add = youtube_ids

    pending_handler = PendingList(
        youtube_ids=to_add,
        task=self,
        auto_start=auto_start,
        flat=flat,
        force=force,
    )
    videos_added = pending_handler.parse_url_list(status=status)

    if auto_start:
        download_pending.delay(auto_only=True)

    if videos_added:
        return f"added {videos_added} Videos to Queue"

    return None


@shared_task(bind=True, name="check_reindex", base=BaseTask)
def check_reindex(self, data=False, extract_videos=False):
    """run the reindex main command"""
    if data:
        # started from frontend through API
        print(f"[task][{self.name}] reindex {data}")
        self.send_progress(["Add items to the reindex Queue."])
        ReindexManual(extract_videos=extract_videos).extract_data(data)

    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] reindex queue is already running")
        self.send_progress(["Reindex Queue is already running."])
        return

    manager.init(self)
    if not data:
        # started from scheduler
        populate = ReindexPopulate()
        print(f"[task][{self.name}] reindex outdated documents")
        self.send_progress(["Add recent documents to the reindex Queue."])
        populate.get_interval()
        populate.add_recent()
        self.send_progress(["Add outdated documents to the reindex Queue."])
        populate.add_outdated()

    handler = Reindex(task=self)
    handler.reindex_all()

    return handler.build_message()


@shared_task(bind=True, name="manual_import", base=BaseTask)
def manual_import(self, ignore_error, prefer_local):
    """called from settings page, to go through import folder"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] manual import is already running")
        self.send_progress(["Manual import is already running."])
        return

    manager.init(self)
    ImportFolderScanner(
        task=self, ignore_error=ignore_error, prefer_local=prefer_local
    ).scan()


@shared_task(bind=True, name="run_backup", base=BaseTask)
def run_backup(self, reason="auto"):
    """called from settings page, dump backup to zip file"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] backup is already running")
        self.send_progress(["Backup is already running."])
        return

    manager.init(self)
    ElasticBackup(reason=reason, task=self).backup_all_indexes()


@shared_task(bind=True, name="restore_backup", base=BaseTask)
def run_restore_backup(self, filename):
    """called from settings page, dump backup to zip file"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] restore is already running")
        self.send_progress(["Restore is already running."])
        return None

    manager.init(self)
    self.send_progress(["Reset your Index"])
    ElasticIndexWrap().reset()
    ElasticBackup(task=self).restore(filename)
    print("index restore finished")

    return f"backup restore completed: {filename}"


@shared_task(bind=True, name="rescan_filesystem", base=BaseTask)
def rescan_filesystem(self, ignore_error, prefer_local):
    """check the media folder for mismatches"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] filesystem rescan already running")
        self.send_progress(["Filesystem Rescan is already running."])
        return

    manager.init(self)
    handler = Scanner(
        task=self, ignore_error=ignore_error, prefer_local=prefer_local
    )
    handler.scan()
    handler.apply()
    thumbnail_check.delay()


@shared_task(bind=True, name="thumbnail_check", base=BaseTask)
def thumbnail_check(self):
    """validate thumbnails"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] thumbnail check is already running")
        self.send_progress(["Thumbnail check is already running."])
        return

    manager.init(self)
    thumbnail = ThumbValidator(task=self)
    thumbnail.validate()
    thumbnail.clean_up()


@shared_task(bind=True, name="resync_metadata", base=BaseTask)
def re_sync_metadata(self):
    """resync metadata to media files"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] metadata re-embed is already running")
        self.send_progress(["Metadata re-embed is already running."])
        return

    manager.init(self)
    MetadataEmbed(task=self).embed()


@shared_task(bind=True, name="subscribe_to", base=BaseTask)
def subscribe_to(self, url_str: str, expected_type: str | bool = False):
    """
    take a list of urls to subscribe to
    optionally validate expected_type channel / playlist
    """
    SubscriptionHandler(url_str, task=self).subscribe(expected_type)


@shared_task(bind=True, name="index_playlists", base=BaseTask)
def index_channel_playlists(self, channel_id):
    """add all playlists of channel to index"""
    channel = YoutubeChannel(channel_id, task=self)
    channel.index_channel_playlists()


@shared_task(name="version_check")
def version_check():
    """check for new updates"""
    ReleaseVersion().check()


@shared_task(bind=True, name="backfill_ai_summary", base=BaseTask)
def backfill_ai_summary(self):
    """backfill AI transcription and summary for downloaded videos missing ai_summary"""
    import os

    from appsettings.src.config import AppConfig
    from common.src.env_settings import EnvironmentSettings
    from common.src.es_connect import ElasticWrap
    from video.src.analyze import AnalyzeService
    from video.src.transcribe import TranscribeService

    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] backfill already running")
        self.send_progress(["AI Backfill already in progress."])
        return None

    manager.init(self)

    config = AppConfig().config
    if not config.get("ai", {}).get("enable_transcribe"):
        self.send_progress(
            ["AI transcription is not enabled. Enable it in Settings first."],
            level="error",
        )
        return None

    # find downloaded videos and repair missing or incomplete AI summaries
    query = {
        "size": 500,
        "_source": ["youtube_id", "media_url", "title", "ai_summary"],
        "query": {
            "bool": {
                "must": [{"term": {"active": True}}],
            }
        },
    }
    response, status = ElasticWrap("ta_video/_search").get(data=query)
    if status != 200:
        self.send_progress(["Failed to query Elasticsearch."], level="error")
        return None

    hits = [
        hit
        for hit in response.get("hits", {}).get("hits", [])
        if needs_ai_backfill(hit.get("_source", {}))
    ]
    total = len(hits)
    if not total:
        self.send_progress(["All videos already have complete AI summaries."])
        return "No videos to process."

    print(f"[task][{self.name}] backfill {total} videos with missing/incomplete ai_summary")
    model_size = config["ai"].get("whisper_model", "base")
    media_dir = EnvironmentSettings.MEDIA_DIR
    processed = 0
    skipped = 0

    for idx, hit in enumerate(hits):
        if self.is_stopped():
            print(f"[task][{self.name}] stopped by user")
            break

        source = hit["_source"]
        youtube_id = source["youtube_id"]
        media_url = source.get("media_url", "")
        title = source.get("title", youtube_id)

        self.send_progress(
            [
                f"AI Backfill: {idx + 1}/{total}",
                f"Processing: {title[:60]}",
            ],
            progress=(idx / total),
        )

        if not media_url:
            skipped += 1
            continue

        media_path = os.path.join(media_dir, media_url)
        if not os.path.exists(media_path):
            print(f"{youtube_id}: media file not found, skip")
            skipped += 1
            continue

        try:
            segments = TranscribeService(youtube_id, media_path, model_size).run()
        except Exception as err:  # pylint: disable=broad-except
            print(f"{youtube_id}: transcription error: {err}")
            skipped += 1
            continue

        if not segments:
            skipped += 1
            continue

        try:
            ai_result = AnalyzeService(youtube_id, segments, config).run()
        except Exception as err:  # pylint: disable=broad-except
            print(f"{youtube_id}: AI analysis error: {err}")
            skipped += 1
            continue

        if ai_result:
            ElasticWrap(f"ta_video/_update/{youtube_id}").post(
                data={"doc": {"ai_summary": ai_result}}
            )
            processed += 1

    summary = f"AI Backfill done: {processed} processed, {skipped} skipped."
    self.send_progress([summary], progress=1.0)
    print(f"[task][{self.name}] {summary}")
    return summary


@shared_task(name="process_ai_for_video", bind=True, base=BaseTask)
def process_ai_for_video(self, youtube_id: str):
    """transcribe and summarize a single video — triggered from video page"""
    import os

    from appsettings.src.config import AppConfig
    from common.src.env_settings import EnvironmentSettings
    from common.src.es_connect import ElasticWrap
    from video.src.analyze import AnalyzeService
    from video.src.index import YoutubeVideo
    from video.src.transcribe import TranscribeService

    TaskManager().init(self)

    config = AppConfig().config
    if not config.get("ai", {}).get("enable_transcribe"):
        self.send_progress(["AI transcription is not enabled."], level="error")
        return None

    # idempotency: skip only when already complete
    video = YoutubeVideo(youtube_id)
    video.get_from_es()
    if not video.json_data:
        self.send_progress([f"{youtube_id}: video not found."], level="error")
        return None

    if has_complete_ai_summary(video.json_data):
        self.send_progress(["已有完整 AI 总结，无需重新处理。"])
        return "already_done"

    title = video.json_data.get("title", youtube_id)
    media_url = video.json_data.get("media_url", "")
    if not media_url:
        self.send_progress([f"未找到媒体文件: {title}"], level="error")
        return None

    media_path = os.path.join(EnvironmentSettings.MEDIA_DIR, media_url)
    if not os.path.exists(media_path):
        self.send_progress([f"媒体文件不存在: {media_url}"], level="error")
        return None

    # step 1: transcribe
    model_size = config["ai"].get("whisper_model", "base")
    self.send_progress(
        [f"开始语音转文字: {title[:60]}", f"Whisper 模型: {model_size}"],
        progress=0.1,
    )

    try:
        segments = TranscribeService(youtube_id, media_path, model_size).run()
    except Exception as err:  # pylint: disable=broad-except
        print(f"{youtube_id}: transcription error: {err}")
        self.send_progress([f"转录失败: {err}"], level="error")
        return None

    if not segments:
        self.send_progress(["转录结果为空，跳过 AI 分析。"], level="error")
        return None

    # step 2: AI summarize
    self.send_progress(
        [f"转录完成，共 {len(segments)} 段", "正在请求 AI 总结..."],
        progress=0.6,
    )

    try:
        ai_result = AnalyzeService(youtube_id, segments, config).run()
    except Exception as err:  # pylint: disable=broad-except
        print(f"{youtube_id}: AI analysis error: {err}")
        self.send_progress([f"AI 分析失败: {err}"], level="error")
        return None

    if ai_result:
        ElasticWrap(f"ta_video/_update/{youtube_id}").post(
            data={"doc": {"ai_summary": ai_result}}
        )
        self.send_progress(["✓ AI 总结已完成，页面即将刷新..."], progress=1.0)
        print(f"[task][{self.name}] done for {youtube_id}")
        return youtube_id

    self.send_progress(["AI 分析返回空结果。"], level="error")
    return None


@shared_task(name="audit_video_integrity", bind=True, base=BaseTask)
def audit_video_integrity(self):
    """self-check active videos and repair missing/incomplete data"""
    manager = TaskManager()
    if manager.is_pending(self):
        print(f"[task][{self.name}] integrity audit already running")
        self.send_progress(["Integrity audit already in progress."])
        return None

    manager.init(self)
    summary = VideoIntegrityAuditor(task=self).run()
    return (
        "Integrity audit done: "
        f"checked {summary['checked']}, "
        f"queued redownload {summary['queued_redownload']}, "
        f"repaired AI {summary['repaired_ai']}, "
        f"skipped AI {summary['skipped_ai']}."
    )
