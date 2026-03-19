import getApiUrl from '../configuration/getApiUrl';
import defaultChannelIcon from '/img/default-channel-icon.jpg';
import normalizeApiPath from '../functions/normalizeApiPath';

type ChannelIconProps = {
  channelId: string;
  channelThumbUrl: string | undefined;
};

const ChannelIcon = ({ channelId, channelThumbUrl }: ChannelIconProps) => {
  const normalized = normalizeApiPath(channelThumbUrl);
  let src = normalized?.startsWith('http') ? normalized : `${getApiUrl()}${normalized}`;

  if (channelThumbUrl === undefined) {
    src = defaultChannelIcon;
  }

  return (
    <img
      src={src}
      alt={`${channelId}-thumb`}
      onError={({ currentTarget }) => {
        currentTarget.onerror = null; // prevents looping
        currentTarget.src = defaultChannelIcon;
      }}
    />
  );
};

export default ChannelIcon;
