import { ArrowUp, Paperclip, Square, X } from "lucide-react";
import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type KeyboardEvent } from "react";

import { postFile } from "../api";
import { Problem, Spinner } from "../components/ui";
import { shrink } from "./images";
import type { Outgoing } from "./store";

const MAX_FILES = 3;
const MAX_LENGTH = 4000;

type Attachment = { key: number; url: string; id?: string };
type Props = {
  running: boolean;
  canStop: boolean;
  draft?: string;
  onSend: (message: Outgoing) => void;
  onStop: () => void;
};

export function Composer({ running, canStop, draft = "", onSend, onStop }: Props) {
  const [text, setText] = useState(draft);
  const [files, setFiles] = useState<Attachment[]>([]);
  const [problem, setProblem] = useState<string>();
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const nextKey = useRef(0);

  useEffect(() => {
    setText(draft);
    input.current?.focus();
  }, [draft]);

  const uploading = files.some((f) => !f.id);
  const ready = text.trim() !== "" && !running && !uploading;

  function send() {
    if (!ready) return;
    onSend({ text: text.trim(), uploadIds: files.map((f) => f.id!), images: files.map((f) => f.url) });
    setText("");
    setFiles([]);
    setProblem(undefined);
  }

  function attach(chosen: File[]) {
    setProblem(undefined);
    const room = MAX_FILES - files.length;
    if (chosen.length > room) setProblem(`You can attach up to ${MAX_FILES} images to one message.`);
    for (const file of chosen.slice(0, room)) {
      const key = nextKey.current++;
      setFiles((all) => [...all, { key, url: URL.createObjectURL(file) }]);
      shrink(file)
        .then((image) => postFile("/api/uploads", image, "receipt.jpg"))
        .then(({ ids }) => setFiles((all) => all.map((f) => (f.key === key ? { ...f, id: ids[0] } : f))))
        .catch((error: Error) => {
          setFiles((all) => all.filter((f) => f.key !== key));
          setProblem(error.message);
        });
    }
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    }
  }

  function onPaste(event: ClipboardEvent) {
    const images = [...event.clipboardData.files].filter((f) => f.type.startsWith("image/"));
    if (images.length > 0) {
      event.preventDefault();
      attach(images);
    }
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    attach([...event.dataTransfer.files]);
  }

  return (
    <div>
      {problem && <Problem>{problem}</Problem>}
      <form
        className={`composer ${dragging ? "composer-drag" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        {files.length > 0 && (
          <ul className="attachments">
            {files.map((f) => (
              <li key={f.key}>
                <img src={f.url} alt="Attached receipt" />
                {f.id ? (
                  <button
                    type="button"
                    aria-label="Remove this image"
                    onClick={() => setFiles((all) => all.filter((x) => x.key !== f.key))}
                  >
                    <X size={13} strokeWidth={3} aria-hidden />
                  </button>
                ) : (
                  <Spinner />
                )}
              </li>
            ))}
          </ul>
        )}
        <textarea
          ref={input}
          rows={1}
          maxLength={MAX_LENGTH}
          value={text}
          placeholder="Ask for leave, claim an expense, or ask about a policy"
          aria-label="Message"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
        />
        <div className="composer-row">
          <input
            ref={picker}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(e) => {
              attach([...(e.target.files ?? [])]);
              e.target.value = "";
            }}
          />
          <button type="button" className="composer-attach" onClick={() => picker.current?.click()}>
            <Paperclip size={16} aria-hidden /> Add receipt
          </button>
          {running && canStop ? (
            <button type="button" className="composer-send" aria-label="Stop" onClick={onStop}>
              <Square size={14} fill="currentColor" aria-hidden />
            </button>
          ) : (
            <button type="submit" className="composer-send" aria-label="Send" disabled={!ready}>
              {running ? <Spinner /> : <ArrowUp size={19} strokeWidth={2.6} aria-hidden />}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
