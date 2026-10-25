import { getJson } from "../../../shared/api/http";

export type RequestLog = {
  id: string; text_id: number | null; text_title: string | null;
  run_id: string | null; provider_call_id: string | null;
  provider: string; model: string; response_model: string | null; task: string;
  created_at: number; duration_ms: number | null; status: string; status_code: number | null;
  error_type: string | null; prompt_tokens: number | null; completion_tokens: number | null;
  total_tokens: number | null; cached_tokens: number | null; estimated_cost_usd: number | null;
};
export type RequestDetail = RequestLog & { request_body: string; response_body: string | null };
export type Usage = { used: number; pending: number; limit: number | null; remaining: number | null; resets_at: string };
export const fetchUsage = () => getJson<Usage>("/api/llm-logs/usage");
export const fetchLogs = (query: { offset: number; text: string; status: string }) => {
  const params = new URLSearchParams({ offset: String(query.offset), limit: "25" });
  if (query.text) params.set("text_id", query.text);
  if (query.status) params.set("status", query.status);
  return getJson<{ items: RequestLog[]; total: number }>(`/api/llm-logs?${params}`);
};
export const fetchLogDetail = (id: string) => getJson<RequestDetail>(`/api/llm-logs/${encodeURIComponent(id)}`);
