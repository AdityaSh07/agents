import { X } from "lucide-react";
import { useRef } from "react";

import { clauseText } from "../format";
import type { Clause } from "../types";

/** A policy clause id. Clicking it shows the full text from the handbook. */
export function ClauseChip({ id, clauses }: { id: string; clauses: Clause[] }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const clause = clauses.find((c) => c.clause_id === id);
  // Text outside any numbered clause gets an id made from its page, which says little to a reader
  const label = clause?.page && /-P\d+-\d+$/.test(id) ? `Page ${clause.page}` : id;
  if (!clause) return <span className="chip">{id}</span>;
  return (
    <>
      <button type="button" className="chip" onClick={() => dialog.current?.showModal()}>
        {label}
      </button>
      <dialog
        ref={dialog}
        className="dialog"
        aria-label={`Policy clause ${id}`}
        onClick={(e) => e.target === dialog.current && dialog.current.close()}
      >
        <div className="dialog-body">
          <button
            type="button"
            className="icon-button dialog-close"
            aria-label="Close"
            onClick={() => dialog.current?.close()}
          >
            <X size={18} aria-hidden />
          </button>
          <span className="chip">{label}</span>
          <h2>{clause.title}</h2>
          <p className="clause-text">{clauseText(clause)}</p>
          {clause.doc && (
            <p className="muted small">
              {clause.doc}, page {clause.page}
            </p>
          )}
        </div>
      </dialog>
    </>
  );
}
