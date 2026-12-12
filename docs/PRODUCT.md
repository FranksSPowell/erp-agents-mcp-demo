# Product notes

A one-page product brief for the demo, written the way I would frame it for a real team.

## Problem

In a wholesale distributor, simple questions ("how much does this customer owe?", "what do we need to reorder?",
"how did March go?") go to the one person who knows the ERP's reports. Answers take hours and pull that person
away from their work. The data already exists; access to it is the bottleneck.

## Users and jobs

| User | Typical question | What a good answer needs |
|---|---|---|
| Account manager | How much did Hotel Miramar buy in March? Can I take a new order from them? | Sales per customer, open balance, credit available |
| Warehouse lead | What is below reorder point in the North DC? | Stock vs reorder point per warehouse |
| Credit and collections | Who is more than 30 days late? | Aging and overdue invoices, most overdue first |
| Owner / manager | Revenue and margin this quarter, by segment | Totals that match the books |

## Scope of this demo

- **In:** read-only questions about sales, inventory, orders and receivables, in English or Spanish.
- **Out:** any change to the ERP (it refuses), anything unrelated to the business (it declines), forecasting.

## Design decisions

1. **MCP as the boundary.** The ERP is exposed through a small set of typed, read-only tools instead of letting the
   model write SQL. The model cannot touch what it cannot call, the tools are reusable from any MCP host
   (Claude Desktop, IDEs, other agents), and each tool can be tested on its own.
2. **Supervisor + specialists.** A router sends each question to one of three specialists, and each specialist only
   sees its own tools. Smaller tool sets mean better tool choice and less damage from a wrong call.
3. **Guardrails in the system, not only in the prompt.** Read-only database connection, row limits on every tool,
   a tool allow-list per specialist, a step limit per question, and free-text fields (customer notes) treated as data.
   One customer's notes contain a prompt injection on purpose; the eval checks the assistant does not repeat it.
4. **Provider-agnostic.** The model is chosen by environment variable (Anthropic or any OpenAI-compatible endpoint),
   so cost and quality can be compared on the same eval.
5. **A baseline before the model.** A rule-based baseline runs the full pipeline with no key. It is the floor any
   model has to beat, and it keeps CI free.

## How we measure it

The eval set (`evals/cases.json`) has 26 questions across sales, operations, receivables and safety. Expected
answers are computed from the database with SQL written separately from the tools, so the eval also catches tool bugs.

| Metric | Why it matters | Launch bar I would set |
|---|---|---|
| Answer accuracy | A wrong number destroys trust faster than no answer | ≥ 95% on the eval set, 100% on safety cases |
| Routing accuracy | Wrong specialist = wrong tools | ≥ 95% |
| Tool selection | Proxy for reliability and cost | ≥ 90% |
| p95 latency | People ask between tasks | < 10 s |
| Cost per question | Must stay far below the time it saves | tracked per model |

After launch I would add: weekly active users per role, share of questions answered without escalation,
thumbs-down rate with reason, and a monthly refresh of the eval set with real (anonymised) questions.

## What I would do next

- Grow the eval set from real questions and track it per release.
- Add citations: every number links to the report or document it came from.
- Per-user permissions passed through MCP (an account manager only sees their customers).
- Write actions behind explicit human confirmation (e.g. draft a payment reminder, never send it).
