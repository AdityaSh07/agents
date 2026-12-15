"""Load the policy PDFs into Pinecone, and their clauses and limits into the database.

Run from backend/:  python -m app.rag.ingest
Run it again whenever the documents or rules.json change.
"""
import sys

from app.config import NotConfigured
from app.db.models import Base
from app.db.seed import credit_quotas
from app.db.session import SessionLocal, engine
from app.rag import vector_store
from app.rag.documents import PolicyError, load_clauses
from app.rag.policy_rules import load_rules, save_policy


def ingest() -> None:
    clauses = load_clauses()
    if not clauses:
        raise PolicyError("There are no policy documents in data/policies yet. See notes.md.")
    rules = load_rules(clauses)

    # New vectors first, then the database, then old vectors, so a failure part-way never
    # leaves search pointing at missing clauses.
    written = vector_store.upsert_clauses(clauses) if vector_store.is_configured() else None
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        save_policy(db, clauses, rules)
        credit_quotas(db)
        db.commit()
    documents = len({c.metadata["doc"] for c in clauses})
    print(f"Saved {len(clauses)} clauses from {documents} PDF(s) to the database.")

    if written is None:
        print("Skipped Pinecone: PINECONE_API_KEY is not set, so policy questions will not work.")
    else:
        removed = vector_store.delete_all_except(written)
        print(f"Pinecone: {len(written)} records written, {removed} old ones removed.")
    if rules is None:
        print("No data/rules.json yet, so leave and claims stay disabled.")
        print("Draft it with: python -m app.rag.extract_rules")
    else:
        print(f"Loaded {len(rules.leave_types)} leave types and "
              f"{len(rules.expense_limits)} expense limits.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        ingest()
    except (PolicyError, NotConfigured) as error:
        sys.exit(str(error))
