<div align="center">

<img src="frontend/public/icon.svg" width="72" alt="PolicyPilot logo">

# PolicyPilot

**An AI assistant for company policy, leave and expenses.**<br>
Ask in plain words. Get a plan that follows the handbook. Nothing is sent until you approve it.

![Python](https://img.shields.io/badge/Python-3.11+-ccff00?style=flat-square&labelColor=141414)
![FastAPI](https://img.shields.io/badge/FastAPI-0.168-ccff00?style=flat-square&labelColor=141414)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-ccff00?style=flat-square&labelColor=141414)
![Pinecone](https://img.shields.io/badge/Pinecone-RAG-ccff00?style=flat-square&labelColor=141414)
![React](https://img.shields.io/badge/React-19-ccff00?style=flat-square&labelColor=141414)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-database-ccff00?style=flat-square&labelColor=141414)

[What it does](#what-it-does) · [RAG architecture](#rag-architecture) · [Agent graph](#how-a-message-is-handled) · [Results](#how-good-are-the-answers) · [Run it](#run-it)

</div>

> [!NOTE]
> This site is a demo, not a business. It is deployed on the Microsoft Azure cloud platform: **[policypilot.adityacodes.me](https://policypilot.adityacodes.me)**. Acme Tech, its handbook and the demo people are made up, and the project has no connection to any real company.

![The chat page, with examples of what you can ask](docs/images/chat.png)

## What it does

Write one message, such as:

> I want Monday off next week, and claim ₹300 for a cab yesterday

PolicyPilot turns it into a plan. It checks your balance, your other leave and the policy limits, and shows the clause behind every rule.

![A plan with a leave problem, a payable claim and the rules the manager will check](docs/images/plan.png)

Here it found that Monday is already booked, so only the cab claim can be sent. It also tells the manager which rules need a human check.

- **Answers with sources.** Policy answers name the handbook clause they come from, such as `LEAVE-4.1`.
- **Several things at once.** Leave and expenses can go in the same message, and you can attach photos of receipts.
- **Rules are code, not AI.** A rule engine checks days, limits, notice and deadlines. The AI never decides what is allowed.
- **You stay in control.** Every request needs your approval first, and then your manager's.
- **Three roles.** Employees ask, managers approve, and HR sees who is away.

Afterwards, every request and balance is on one page:

![Leave balances and the status of each request](docs/images/requests.png)

## RAG architecture

RAG means the AI first looks up the right parts of the handbook, then answers only from those. PolicyPilot also checks its own answer before showing it.

<div align="center">
<img src="docs/images/rag-architecture.png" width="720" alt="RAG architecture: the handbook is split into clauses and stored. A question is reworded, searched and reranked. The answer is written from the clauses found, then checked for support and usefulness, with a limited number of retries.">
</div>

| Step | What happens |
|---|---|
| **Split by clause** | The PDF is cut at its own clause numbers, so every answer can name an exact rule. |
| **Reword and search** | Three versions of the question are searched and reranked, then the best clauses are merged. |
| **Grade** | If the clauses cover only part of the question, it searches again for what is missing. |
| **Check support** | Every statement must be in the clauses. The quotes given as proof are compared with the handbook by code. |
| **Check usefulness** | An answer that misses the question leads to a new search. |
| **Stop safely** | Retries and time are limited. If nothing can be confirmed, it says so and suggests asking HR. |

The diagram is made with [Mermaid](https://mermaid.js.org). Its source is [rag-architecture.mmd](docs/images/rag-architecture.mmd).

## How good are the answers?

Tested on 40 new questions: simple ones, questions with several parts, questions the handbook does not cover, and tricks.

| What was measured | Result |
|---|---|
| Right answers overall | **35 of 40** (88%) |
| Needed clauses found (recall) | 93% |
| Found clauses that were useful (precision) | 62% |
| Answers with every needed fact (completeness) | 85% |
| Answers with a made-up fact | 1 of 31 |
| Said "not in the policies" when that was true | 6 of 6 |
| Usual time per answer | 5 seconds |

This is a small test on one short handbook. The questions were written and judged by an AI, Claude, not by a person. Every question, every mistake and the method are in the [full evaluation](docs/rag-evaluation.md).

## How a message is handled

The agent is a [LangGraph](https://www.langchain.com/langgraph) graph: a set of small steps, with fixed paths between them. The small text in each box is the step's name in the code.

<div align="center">
<img src="docs/images/agent-graph.png" width="720" alt="Agent graph: a message is checked for attacks, then sorted into small talk, a policy question or something to do. For leave and claims, the agent plans, looks things up, checks the rules and waits for a decision. Approving sends the request to the manager, and changing the plan checks it again.">
</div>

1. **Guard.** A quick check stops obvious attacks before any AI call.
2. **Understand.** The AI sorts the message: small talk, a policy question, or something to do.
3. **Look up.** A policy question goes through the RAG steps above. For leave and expenses, the AI plans which tools to use.
4. **Check.** The rule engine compares the plan with the handbook's limits.
5. **Approve.** The agent stops and waits for you. You can approve, change or drop the plan.
6. **Send.** The request goes to the manager, and a notification is sent.

The graph is defined in [graph.py](backend/app/agent/graph.py), and the source of the diagram is [agent-graph.mmd](docs/images/agent-graph.mmd).

**Built to be safe:** who you are comes from your login, never from the AI. An approval works once, only for the exact plan you saw. The AI has no tool to approve anything.

## Built with

| Part | Tools |
|---|---|
| Agent | LangGraph, with its tools on an MCP server |
| AI models | Nemotron on NVIDIA, with Groq as the fallback |
| Search | Pinecone, with hosted embedding and reranking |
| Backend | FastAPI, SQLAlchemy, PostgreSQL |
| Frontend | React, TypeScript, Vite |
| Hosting | A Microsoft Azure virtual machine, with Caddy for HTTPS and Neon for the database |
| Other | LangSmith for tracing, slowapi for rate limits |

## Run it

You need Python 3.11 or newer, Node.js 22, PostgreSQL, and API keys for [NVIDIA](https://build.nvidia.com) and [Pinecone](https://www.pinecone.io).

**1. Install**

```bash
pip install -r backend/requirements.txt
cd frontend
npm install
npm run build
cd ..
```

**2. Set up**

Create an empty PostgreSQL database named `policypilot`. Copy `.env.example` to `.env` and fill in:

| Setting | Needed for |
|---|---|
| `DATABASE_URL`, `JWT_SECRET` | Starting the app |
| `NVIDIA_API_KEY` | The assistant |
| `PINECONE_API_KEY` | Policy questions |
| `GROQ_API_KEY` | Optional: takes over when NVIDIA is down |

**3. Load the handbook and the demo data**

```bash
cd backend
python -m app.rag.ingest
python -m app.db.seed
```

> [!WARNING]
> `app.db.seed` deletes everything in the app's database before it loads the demo data.

**4. Start**

```bash
uvicorn app.main:app
```

Open http://localhost:8000 and pick a demo account: an employee, a manager or HR.

To use your own handbook, put the PDF in `backend/data/policies/` and run `python -m app.rag.extract_rules`. Check the limits it writes to `data/rules.draft.json`, rename that file to `rules.json`, then do step 3 again.

## Good to know

- **Pinecone's free plan** allows 500 rerank requests a month for each model. One question uses about 4 or 5, so that is roughly 110 policy questions.
- **Run it as one process.** Rate limits and double-click protection are kept in memory.
- **Sign-up does not check email addresses.** That is fine for a demo, but not for real use.

## Project layout

```
backend/
  app/agent/           the agent: its steps, prompts and planning
  app/rag/             loading the handbook, searching, answering
  app/rules/           the rule engine
  app/tools/           leave, claims, approvals and receipts
  app/api/, app/auth/  the web API and login
  app/notifications/   in-app messages
  mcp_server/          gives the tools to the agent
  data/                the handbook PDF and its limits
frontend/src/          the React app
docs/                  fixes and the evaluation
```

| Read more | |
|---|---|
| [docs/rag-evaluation.md](docs/rag-evaluation.md) | How the answers were tested, and what went wrong |
| [docs/ai-fixes.md](docs/ai-fixes.md) | Mistakes in AI-written code, and how they were fixed |
