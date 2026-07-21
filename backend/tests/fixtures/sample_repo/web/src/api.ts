export interface Note {
  text: string;
  tags: string[];
}

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  if (!response.ok) {
    throw new ApiError(response.status);
  }
  return response.json();
}

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`Request failed with ${status}`);
  }

  isRetryable = () => this.status >= 500 || this.status === 429;
}

export const notesApi = {
  list: () => request<Note[]>("/notes"),
  async add(text: string) {
    return request<Note>("/notes", { method: "POST", body: text });
  },
};
