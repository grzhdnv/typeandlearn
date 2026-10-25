// Decode JSON at its actual boundaries; never replace literal backslash sequences.
const parse = (value: string): unknown => {
  try { return JSON.parse(value); } catch { return value; }
};

export function readableData(value: unknown): string {
  if (typeof value === "string") return value;
  if (value == null) return String(value);
  if (Array.isArray(value)) {
    if (value.every(item => typeof item !== "object" && !String(item).includes("\n"))) return JSON.stringify(value);
    return value.map((item, index) => `${index}: ${readableData(item)}`).join("\n");
  }
  if (typeof value === "object") return Object.entries(value).map(([key, item]) => {
    const text = readableData(item);
    return `${key}: ${text.includes("\n") ? `\n${text.split("\n").map(line => `  ${line}`).join("\n")}` : text}`;
  }).join("\n");
  return String(value);
}

export function readableContent(value: unknown): string {
  return readableData(typeof value === "string" ? parse(value) : value);
}

type Message = { role?: string; content?: unknown; tool_calls?: Array<{ function?: { name?: string; arguments?: string } }> };
const messageText = (message: Message) => [
  message.content == null ? "" : readableContent(message.content),
  ...(message.tool_calls || []).map(call => `${call.function?.name || "Tool call"}\n${readableContent(call.function?.arguments || "")}`),
].filter(Boolean).join("\n\n");

export function requestMessages(body: string | null | undefined): Array<{ role: string; text: string }> {
  const data = body == null ? null : parse(body);
  if (data && typeof data === "object" && "messages" in data && Array.isArray(data.messages)) {
    return data.messages.map((message: Message) => ({ role: message.role || "message", text: messageText(message) }));
  }
  return [{ role: "request", text: body ?? "No request recorded." }];
}

export function responseText(body: string | null | undefined): string {
  if (body == null) return "No response received.";
  const data = parse(body);
  if (data && typeof data === "object" && "choices" in data && Array.isArray(data.choices)) {
    return data.choices.map(choice => choice.message ? messageText(choice.message) : readableData(choice)).join("\n\n");
  }
  return readableData(data);
}
