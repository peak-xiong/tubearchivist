import APIClient from '../../functions/APIClient';

const triggerVideoAI = async (videoId: string) => {
  return APIClient(`/api/video/${videoId}/ai-summary/`, {
    method: 'POST',
  });
};

export default triggerVideoAI;
