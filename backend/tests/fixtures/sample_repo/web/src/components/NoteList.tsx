import type { Note } from "@/api";
import { label } from "../format";

type Props = { notes: Note[]; onPick: (note: Note) => void };

export const NoteList = ({ notes, onPick }: Props) => {
  const renderNote = (note: Note) => (
    <li key={note.text} onClick={() => onPick(note)}>
      {label(note)}
    </li>
  );

  return <ul>{notes.map((note) => renderNote(note))}</ul>;
};
