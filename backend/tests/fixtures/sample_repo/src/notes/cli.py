import sys

from notes.store import NoteStore, StoreError


def main(argv):
    store = NoteStore("notes.jsonl")
    match argv:
        case ["add", text]:
            store.add(text)
        case ["search", text]:
            for note in store.search(text):
                print(note["text"])
        case _:
            raise StoreError("usage: add TEXT | search TEXT")


if __name__ == "__main__":
    main(sys.argv[1:])
