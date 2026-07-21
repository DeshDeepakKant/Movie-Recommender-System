// Plain JavaScript, shared with the old client.
export function shorten(text, limit = 80) {
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

export const label = (note) => {
  const tags = note.tags ?? [];
  return tags.length && note.text ? `${shorten(note.text)} (${tags.join(", ")})` : shorten(note.text);
};
