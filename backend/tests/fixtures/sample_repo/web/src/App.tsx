import { useEffect, useState } from "react";

import { notesApi, type Note } from "./api";
import { NoteList } from "./components/NoteList";
import * as format from "./format";

export default function App() {
  const [notes, setNotes] = useState<Note[]>([]);
  const [picked, setPicked] = useState<Note | null>(null);

  useEffect(() => {
    notesApi.list().then(setNotes);
  }, []);

  return (
    <main>
      <h1>{picked ? format.shorten(picked.text, 20) : "Notes"}</h1>
      <NoteList notes={notes} onPick={setPicked} />
    </main>
  );
}
