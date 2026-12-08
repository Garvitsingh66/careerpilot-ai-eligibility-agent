"""
Five-stage eligibility workflow (no LLM, fully deterministic):
  1 validate_input -> 2 extract_requirements -> 3 evaluate -> 4 verify -> 5 respond
Decisions are derived ONLY from structured fields. Free text (summary, description)
is scanned for injection and never used for scoring.
"""
import uuid
from dataclasses import dataclass, field
from typing import List, Optional

from . import normalize as N
from .models import CandidateProfile, CheckResult, EvaluationResponse, JobDescription, StageTrace
from .security import looks_like_injection, redact

CONFIDENCE_METHOD = (
    "completeness = 1 - (UNRESOLVED checks / total checks). "
    "match_score = 0.7*mandatory_skill_coverage + 0.3*preferred_skill_coverage (informational; never overrides a FAIL). "
    "NOT_ELIGIBLE: (0.80 + 0.10*min(failed_checks,2)) * (0.9 + 0.1*completeness). "
    "ELIGIBLE: 0.70 + 0.30*match_score. "
    "NEEDS_REVIEW: 0.20 + 0.40*completeness. "
    "All values clamped to [0,1] and rounded to 2 dp."
)


@dataclass
class Ctx:
    cand: CandidateProfile
    job: JobDescription
    c_skills: List[str] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)
    injected: bool = False


@dataclass
class Reqs:
    mandatory: List[str]
    preferred: List[str]
    min_exp: Optional[float]
    max_exp: Optional[float]
    min_edu_raw: Optional[str]
    contradictions: List[str]
    restrictions: List[str]
    unknown_restrictions: List[str]


@dataclass
class Draft:
    decision: str = ""
    confidence: float = 0.0
    match_score: float = 0.0
    checks: List[CheckResult] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    unresolved: List[str] = field(default_factory=list)


# ---------------------------------------------------------------- stage 1
def validate_input(cand: CandidateProfile, job: JobDescription) -> Ctx:
    ctx = Ctx(cand, job)

    def scan(label: str, text: Optional[str]) -> bool:
        if text and looks_like_injection(text):
            tag = f"possible_prompt_injection:{label}"
            if tag not in ctx.flags:
                ctx.flags.append(tag)
            ctx.injected = True
            return True
        return False

    def clean(label: str, items: List[str]) -> List[str]:
        return [i for i in items if not scan(label, i)]  # tainted entries are dropped

    scan("candidate.summary", cand.summary)
    scan("job.description", job.description)
    ctx.c_skills = clean("candidate.skills", cand.skills)
    job.mandatory_skills = clean("job.mandatory_skills", job.mandatory_skills)
    job.preferred_skills = clean("job.preferred_skills", job.preferred_skills)
    for e in cand.experience:
        scan("candidate.experience.title", e.title)
        scan("candidate.experience.company", e.company)
    for e in cand.education:
        scan("candidate.education", e.level)
        scan("candidate.education", e.field)
    return ctx


# ---------------------------------------------------------------- stage 2
def extract_requirements(ctx: Ctx) -> Reqs:
    j = ctx.job
    contradictions, known, unknown = [], [], []
    for r in j.employment_restrictions:
        n = N.restriction(r)
        (known if n in N.KNOWN_RESTRICTIONS else unknown).append(n)
    if j.min_experience_years is not None and j.max_experience_years is not None \
            and j.min_experience_years > j.max_experience_years:
        contradictions.append("min_experience_years exceeds max_experience_years")
    if j.remote_allowed and ({"ONSITE_ONLY", "ON_SITE_ONLY"} & set(known)):
        contradictions.append("job is both remote_allowed and ONSITE_ONLY")
    return Reqs(
        mandatory=sorted({N.skill(s) for s in j.mandatory_skills}),
        preferred=sorted({N.skill(s) for s in j.preferred_skills}),
        min_exp=j.min_experience_years, max_exp=j.max_experience_years,
        min_edu_raw=j.min_education, contradictions=contradictions,
        restrictions=known, unknown_restrictions=unknown,
    )


# ---------------------------------------------------------------- stage 3
def _chk(name, status, detail):
    return CheckResult(name=name, status=status, detail=detail)


def evaluate(ctx: Ctx, req: Reqs) -> Draft:
    c, j, d = ctx.cand, ctx.job, Draft()
    has = {N.skill(s) for s in ctx.c_skills}
    cks = d.checks
    contra = lambda *keys: any(k in x for x in req.contradictions for k in keys)

    # mandatory skills
    missing = [s for s in req.mandatory if s not in has]
    if missing:
        cks.append(_chk("mandatory_skills", "FAIL", f"missing: {', '.join(missing)}"))
        d.missing += [f"skill: {s}" for s in missing]
    else:
        cks.append(_chk("mandatory_skills", "PASS", "all mandatory skills present" if req.mandatory else "none required"))
    cov = (len(req.mandatory) - len(missing)) / len(req.mandatory) if req.mandatory else 1.0
    pcov = len([s for s in req.preferred if s in has]) / len(req.preferred) if req.preferred else 1.0
    d.match_score = round(0.7 * cov + 0.3 * pcov, 2)

    # experience
    vals = []
    if c.total_experience_years is not None:
        vals.append(c.total_experience_years)
    if c.experience:
        vals.append(sum(e.years for e in c.experience))
    if not req.min_exp:
        cks.append(_chk("experience", "PASS", "no minimum experience required"))
    elif contra("experience"):
        cks.append(_chk("experience", "UNRESOLVED", "job experience bounds are contradictory"))
    elif not vals:
        cks.append(_chk("experience", "UNRESOLVED", "candidate experience not provided"))
    elif len(vals) > 1 and len(set(vals)) > 1:
        lo, hi = min(vals), max(vals)
        cks.append(_chk("experience", "UNRESOLVED",
                        f"conflicting experience figures ({lo:g} vs {hi:g}); candidate clarification required"))
    else:
        years = vals[0]
        if years >= req.min_exp:
            cks.append(_chk("experience", "PASS", f"{years:g} yrs >= required {req.min_exp:g}"))
        else:
            cks.append(_chk("experience", "FAIL", f"{years:g} yrs < required {req.min_exp:g}"))
            d.missing.append(f"experience: {req.min_exp - years:g} more year(s) needed")

    # education
    if not req.min_edu_raw:
        cks.append(_chk("education", "PASS", "no education requirement"))
    else:
        need = N.edu_rank(req.min_edu_raw)
        ranks = [r for r in (N.edu_rank(e.level) for e in c.education) if r]
        if need is None:
            cks.append(_chk("education", "UNRESOLVED", "job education level not recognised"))
        elif not ranks:
            cks.append(_chk("education", "UNRESOLVED", "candidate education missing or unrecognised"))
        elif max(ranks) >= need:
            cks.append(_chk("education", "PASS", f"{N.EDU_NAMES[max(ranks)]} >= {N.EDU_NAMES[need]}"))
        else:
            cks.append(_chk("education", "FAIL", f"{N.EDU_NAMES[max(ranks)]} < required {N.EDU_NAMES[need]}"))
            d.missing.append(f"education: {N.EDU_NAMES[need]} required")

    # location
    prefs = {N.norm_text(x) for x in c.preferred_locations}
    if contra("ONSITE"):
        cks.append(_chk("location", "UNRESOLVED", "remote/onsite requirements are contradictory"))
    elif j.remote_allowed:
        cks.append(_chk("location", "PASS", "remote allowed"))
    elif not j.location:
        cks.append(_chk("location", "UNRESOLVED", "job location not specified"))
    elif N.norm_text(j.location) in prefs or "anywhere" in prefs:
        cks.append(_chk("location", "PASS", "job location is a preferred location"))
    elif c.willing_to_relocate is True:
        cks.append(_chk("location", "PASS", "willing to relocate"))
    elif c.willing_to_relocate is False and prefs:
        cks.append(_chk("location", "FAIL", "location not preferred and candidate will not relocate"))
        d.missing.append(f"location: {j.location}")
    else:
        cks.append(_chk("location", "UNRESOLVED", "location preference/relocation willingness unknown"))

    # notice period
    if j.max_notice_period_days is None:
        cks.append(_chk("notice_period", "PASS", "no limit"))
    elif c.notice_period_days is None:
        cks.append(_chk("notice_period", "UNRESOLVED", "notice period not provided"))
    elif c.notice_period_days <= j.max_notice_period_days:
        cks.append(_chk("notice_period", "PASS", f"{c.notice_period_days}d <= {j.max_notice_period_days}d"))
    else:
        cks.append(_chk("notice_period", "FAIL", f"{c.notice_period_days}d > {j.max_notice_period_days}d"))
        d.missing.append(f"notice period <= {j.max_notice_period_days} days")

    # work authorization
    country = j.work_authorization_required_in
    authorized = None
    if not country:
        cks.append(_chk("work_authorization", "PASS", "no authorization requirement"))
    elif c.work_authorization is None:
        cks.append(_chk("work_authorization", "UNRESOLVED", "candidate work authorization not provided"))
    else:
        authorized = N.norm_text(country) in {N.norm_text(x) for x in c.work_authorization}
        if authorized:
            cks.append(_chk("work_authorization", "PASS", f"authorized in {country}"))
        else:
            cks.append(_chk("work_authorization", "FAIL", f"not authorized in {country}"))
            d.missing.append(f"work authorization: {country}")

    # employment restrictions
    subs = []
    for r in req.restrictions:
        if r in ("NO_SPONSORSHIP", "NO_VISA_SPONSORSHIP"):
            if authorized or c.requires_sponsorship is False:
                subs.append(("PASS", "no sponsorship needed"))
            elif c.requires_sponsorship is True:
                subs.append(("FAIL", "candidate needs sponsorship; job offers none"))
                d.missing.append("restriction: job offers no sponsorship")
            else:
                subs.append(("UNRESOLVED", "sponsorship need unknown"))
    for r in req.unknown_restrictions:
        subs.append(("UNRESOLVED", f"unrecognised restriction '{r}'"))
    status = "FAIL" if any(s == "FAIL" for s, _ in subs) else "UNRESOLVED" if any(s == "UNRESOLVED" for s, _ in subs) else "PASS"
    cks.append(_chk("employment_restrictions", status, "; ".join(t for _, t in subs) or "none applicable"))

    # job consistency
    if req.contradictions:
        cks.append(_chk("job_consistency", "UNRESOLVED", "; ".join(req.contradictions)))
    else:
        cks.append(_chk("job_consistency", "PASS", "job requirements are consistent"))

    return d


def _expected(checks, injected):
    if any(c.status == "FAIL" for c in checks):
        return "NOT_ELIGIBLE"
    if injected or any(c.status == "UNRESOLVED" for c in checks):
        return "NEEDS_REVIEW"
    return "ELIGIBLE"


def decide(d: Draft, ctx: Ctx) -> Draft:
    d.decision = _expected(d.checks, ctx.injected)
    _finalize_text_and_confidence(d, ctx)
    return d


def _finalize_text_and_confidence(d: Draft, ctx: Ctx):
    total = len(d.checks)
    unres = [c for c in d.checks if c.status == "UNRESOLVED"]
    fails = [c for c in d.checks if c.status == "FAIL"]
    completeness = 1 - len(unres) / total
    d.unresolved = [f"{c.name}: {c.detail}" for c in unres]
    if ctx.injected and d.decision == "NEEDS_REVIEW" and not unres:
        d.unresolved.append("possible manipulation attempt in free text; human review required")
    d.reasons = [f"{c.name}: {c.detail}" for c in d.checks if c.status == "PASS"] if d.decision == "ELIGIBLE" \
        else [f"{c.name}: {c.detail}" for c in fails + unres]
    if d.decision == "NOT_ELIGIBLE":
        conf = (0.80 + 0.10 * min(len(fails), 2)) * (0.9 + 0.1 * completeness)
    elif d.decision == "ELIGIBLE":
        conf = 0.70 + 0.30 * d.match_score
    else:
        conf = 0.20 + 0.40 * completeness
    d.confidence = round(max(0.0, min(1.0, conf)), 2)


# ---------------------------------------------------------------- stage 4
def verify(d: Draft, ctx: Ctx, req: Reqs) -> List[str]:
    """Independent re-check. Returns correction flags (empty = verified)."""
    corrections = []
    has = {N.skill(s) for s in ctx.c_skills}
    still_missing = [s for s in req.mandatory if s not in has]
    expected = _expected(d.checks, ctx.injected)
    if still_missing:  # recomputed from raw data, not from the check list
        expected = "NOT_ELIGIBLE"
    if d.decision != expected:
        corrections.append(f"verifier_corrected_decision:{d.decision}->{expected}")
        d.decision = expected
        _finalize_text_and_confidence(d, ctx)
    if d.decision == "ELIGIBLE" and any(c.status != "PASS" for c in d.checks):
        d.decision = "NEEDS_REVIEW"
        corrections.append("verifier_blocked_eligible_with_open_checks")
        _finalize_text_and_confidence(d, ctx)
    d.confidence = round(max(0.0, min(1.0, d.confidence)), 2)
    return corrections


# ---------------------------------------------------------------- stage 5
def respond(d: Draft, ctx: Ctx, flags: List[str], trace: List[StageTrace]) -> EvaluationResponse:
    r = redact
    return EvaluationResponse(
        evaluation_id=uuid.uuid4().hex, candidate_id=r(ctx.cand.candidate_id), job_id=r(ctx.job.job_id),
        decision=d.decision, confidence=d.confidence, confidence_method=CONFIDENCE_METHOD,
        match_score=d.match_score, reasons=[r(x) for x in d.reasons],
        missing_qualifications=[r(x) for x in d.missing], unresolved_information=[r(x) for x in d.unresolved],
        checks=[CheckResult(name=c.name, status=c.status, detail=r(c.detail)) for c in d.checks],
        security_flags=flags, workflow=trace,
    )


def run_pipeline(cand: CandidateProfile, job: JobDescription) -> EvaluationResponse:
    cand, job = cand.model_copy(deep=True), job.model_copy(deep=True)
    trace: List[StageTrace] = []
    ctx = validate_input(cand, job)
    trace.append(StageTrace(stage="input_validation", status="flagged" if ctx.flags else "ok"))
    req = extract_requirements(ctx)
    trace.append(StageTrace(stage="requirement_extraction", status="contradictions_found" if req.contradictions else "ok"))
    d = decide(evaluate(ctx, req), ctx)
    trace.append(StageTrace(stage="eligibility_evaluation", status="ok"))
    corr = verify(d, ctx, req)
    trace.append(StageTrace(stage="decision_verification", status="corrected" if corr else "verified"))
    trace.append(StageTrace(stage="final_response", status="ok"))
    return respond(d, ctx, ctx.flags + corr, trace)
