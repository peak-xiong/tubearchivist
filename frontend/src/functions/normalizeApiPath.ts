const normalizeApiPath = (value?: string | null) => {
  if (!value) {
    return value;
  }

  if (value.startsWith('http://') || value.startsWith('https://')) {
    return value;
  }

  const cacheMarker = '/data/cache/';
  const mediaMarker = '/mnt/tubearchivist-s3/';

  if (value.includes(cacheMarker)) {
    const [, relative] = value.split(cacheMarker, 2);
    return `/cache/${relative}`;
  }

  if (value.startsWith(mediaMarker)) {
    return `/media/${value.slice(mediaMarker.length)}`;
  }

  return value;
};

export default normalizeApiPath;
