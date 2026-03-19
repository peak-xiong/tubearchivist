import APIClient, { ApiResponseType } from '../../functions/APIClient';

export type AISummarySegmentType = {
  timestamp: string;
  seconds: number;
  text: string;
};

export type AISummaryType = {
  summary: string;
  summary_segments: AISummarySegmentType[];
  ai_model: string;
  created: number;
};

export type AISummaryResponseType = AISummaryType | { ai_summary: null };

const loadVideoAISummary = async (
  youtubeId: string,
): Promise<ApiResponseType<AISummaryResponseType>> => {
  return APIClient<AISummaryResponseType>(`/api/video/${youtubeId}/ai-summary/`);
};

export default loadVideoAISummary;
