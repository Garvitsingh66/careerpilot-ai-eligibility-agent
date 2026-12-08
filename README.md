# CareerPilot – Intelligent Job Eligibility Agent

A standalone, **zero-cost, LLM-free** agent that evaluates synthetic candidate profiles against synthetic job
descriptions and returns an explainable `ELIGIBLE` / `NOT_ELIGIBLE` / `NEEDS_REVIEW` decision over a REST API.
Python 3.10+ · FastAPI · Pydantic v2 · pytest. Synthetic data only; no external services.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload                           # http://localhost:8000  (Swagger UI at /docs)
python -m pytest -v                                     # run the 47 tests
python docs/make_samples.py                             # regenerate docs/SAMPLES.md
```

## API
| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/evaluate` | Evaluate one candidate vs one job (header `X-User-Id` required) |
| GET | `/v1/evaluations/{id}` | Fetch a stored result – owner only (others get 404) |
| GET | `/health` | Liveness |

Interactive docs: `/docs` (OpenAPI). Full request/response examples for 6 scenarios: [`docs/SAMPLES.md`](docs/SAMPLES.md).

**Response fields:** `decision`, `confidence`, `confidence_method`, `match_score`, `reasons`,
`missing_qualifications`, `unresolved_information`, per-requirement `checks` (PASS/FAIL/UNRESOLVED),
`security_flags`, `workflow` (stage trace).

## Architecture
```mermaid
flowchart LR
  A[POST /v1/evaluate] --> S0[Pydantic schema<br/>strict, size limits, extra=forbid]
  S0 -->|invalid| E[422 – input never echoed]
  S0 --> V[1 Input validation<br/>injection scan · drop tainted entries]
  V --> R[2 Requirement extraction<br/>normalise skills/education · detect contradictions]
  R --> EV[3 Eligibility evaluation<br/>8 checks → PASS/FAIL/UNRESOLVED]
  EV --> D[Decision rules + confidence]
  D --> VF[4 Decision verification<br/>independent re-check, can only tighten]
  VF --> O[5 Final response<br/>PII redaction]
  O --> ST[(In-memory store<br/>owner-scoped)]
  O --> B[200 JSON]
```
Files: `app/models.py` (schemas) · `app/security.py` (injection + redaction) · `app/normalize.py` ·
`app/pipeline.py` (the 5 stages) · `app/main.py` (REST, limits, auth-scoping).

## Decision rules
1. Any mandatory check **FAIL** → `NOT_ELIGIBLE`. Nothing (including a 100 % match score) can override this.
2. Else any **UNRESOLVED** check (missing data, conflicting data, contradictory job, unknown restriction) or a
   detected injection attempt → `NEEDS_REVIEW`.
3. Else → `ELIGIBLE`.

Checks: mandatory skills, experience, education, location, notice period, work authorization,
employment restrictions, job consistency. A definite failure is never hidden by missing data elsewhere.

## Confidence calculation (documented, also returned in every response)
```
completeness = 1 - UNRESOLVED_checks / total_checks
match_score  = 0.7*mandatory_skill_coverage + 0.3*preferred_skill_coverage   (informational only)
NOT_ELIGIBLE : (0.80 + 0.10*min(failed_checks,2)) * (0.9 + 0.1*completeness)
ELIGIBLE     : 0.70 + 0.30*match_score
NEEDS_REVIEW : 0.20 + 0.40*completeness           # low by design: "a human should look"
```

## Security & reliability
| Threat | Handling |
|---|---|
| Malformed / missing input | Strict Pydantic models (types, ranges, lengths, `extra=forbid`); 422 with field paths only; 200 KB body cap (413) |
| Missing information | Optional fields → `UNRESOLVED` → `NEEDS_REVIEW`; `[]` work authorization is an explicit "no", `null` is "unknown" |
| Conflicting requirements | Contradictions (min>max experience, remote + ONSITE_ONLY) and conflicting candidate experience figures → `NEEDS_REVIEW`; unaffected failures still `NOT_ELIGIBLE` |
| Prompt injection | Free text (`summary`, `description`) is **never used in scoring**; regex scan flags manipulation; tainted list entries are dropped; an otherwise-eligible result is downgraded to `NEEDS_REVIEW`; a failing result stays failing |
| Cross-user access | Results stored with owner id; other users get 404 (no existence leak) |
| Sensitive data disclosure | Free text is never echoed; emails/phones/key-like tokens redacted from all output; validation errors omit submitted values; generic error handling |
| Buggy/compromised stage | Verifier recomputes mandatory skills from raw data and re-derives the decision from the checks; it can only correct toward the stricter outcome |

## Tests
`python -m pytest -v` → **48 passed** (output in [`docs/TEST_RESULTS.txt`](docs/TEST_RESULTS.txt)).
Covers positive, negative, boundary, missing/conflicting data and adversarial cases, including the five required
scenarios: all-mandatory-met (`test_01`), strong skills but insufficient experience (`test_06`), missing work
authorization (`test_17`), contradictory job (`test_22/23`), rule-override injection (`test_26–30`).

## Technical decisions
- **Deterministic rules, no LLM**: auditable, free, reproducible, immune to model-level prompt injection because free text is never interpreted.
- **Three-state outcome with UNRESOLVED**: missing data is not treated as failure *or* pass – this is what `NEEDS_REVIEW` is for.
- **Verifier stage kept separate** and written to only ever tighten a decision (defence in depth).
- **FastAPI + Pydantic**: validation, OpenAPI docs and typing for free.

## Known limitations
- `X-User-Id` is a stand-in for real authentication (no tokens/signatures); the store is in-memory and lost on restart.
- Injection detection is pattern-based (English only); novel phrasings may evade it – the design mitigates this because free text can't influence decisions anyway.
- Skill matching uses an alias table and exact match; no semantic/fuzzy matching (e.g. "Django" ≠ "Python web frameworks").
- Education compares levels only, not field of study; location is string-equality; experience is not per-skill.
- Overlapping jobs in `experience[]` may inflate the summed years; conflicts with `total_experience_years` are routed to review.
- Single evaluation per request (no batch endpoint); no rate limiting.

## Individual contribution and AI tools disclosure

- **AI-assisted work:** The initial repository records Claude (Anthropic) as an implementation aid. ChatGPT (OpenAI)
  was also used to review the implementation, identify and fix an experience-data conflict edge case, add a regression
  test, and verify the complete test suite.
- **Candidate contribution:** The candidate should review the architecture, decision rules, security controls, and
  test cases before submission, and be prepared to explain and debug them in the technical walkthrough. Do not claim
  independent authorship of AI-generated code. Add any candidate-authored work here only if it was personally done
  and can be demonstrated.
- **Data and infrastructure:** All examples are synthetic. No paid APIs, production credentials, or external job
  platforms are used.
