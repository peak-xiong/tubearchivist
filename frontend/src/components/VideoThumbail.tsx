import getApiUrl from '../configuration/getApiUrl';
import defaultVideoThumb from '/img/default-video-thumb.jpg';
import normalizeApiPath from '../functions/normalizeApiPath';

type VideoThumbailProps = {
  videoThumbUrl: string | undefined;
};

const VideoThumbnail = ({ videoThumbUrl }: VideoThumbailProps) => {
  const normalized = normalizeApiPath(videoThumbUrl);
  let src = normalized?.startsWith('http') ? normalized : `${getApiUrl()}${normalized}`;

  if (videoThumbUrl === undefined) {
    src = defaultVideoThumb;
  }

  return (
    <img
      src={src}
      alt="video_thumb"
      onError={({ currentTarget }) => {
        currentTarget.onerror = null; // prevents looping
        currentTarget.src = defaultVideoThumb;
      }}
    />
  );
};

export default VideoThumbnail;
