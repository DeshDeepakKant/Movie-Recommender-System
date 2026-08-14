/** Half-written answers, kept in this browser tab so that reloading the page cannot lose them. */
const key = (interviewId: string) => `ai-interviewer.draft.${interviewId}`

export const loadDraft = (interviewId: string): string =>
  sessionStorage.getItem(key(interviewId)) ?? ''

export function saveDraft(interviewId: string, text: string): void {
  if (text) sessionStorage.setItem(key(interviewId), text)
  else sessionStorage.removeItem(key(interviewId))
}
