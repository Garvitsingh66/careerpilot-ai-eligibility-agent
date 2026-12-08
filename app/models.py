"""Pydantic schemas: the first line of defence against malformed input."""
from typing import Annotated, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ShortStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Years = Annotated[float, Field(ge=0, le=60)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown keys -> 422


class Education(_Strict):
    level: ShortStr
    field: Optional[ShortStr] = None


class WorkExperience(_Strict):
    title: ShortStr
    company: Optional[ShortStr] = None
    years: Years


class CandidateProfile(_Strict):
    candidate_id: ShortStr
    skills: List[ShortStr] = Field(default_factory=list, max_length=100)
    total_experience_years: Optional[Years] = None
    experience: List[WorkExperience] = Field(default_factory=list, max_length=30)
    education: List[Education] = Field(default_factory=list, max_length=10)
    preferred_locations: List[ShortStr] = Field(default_factory=list, max_length=20)
    willing_to_relocate: Optional[bool] = None
    notice_period_days: Optional[Annotated[int, Field(ge=0, le=730)]] = None
    # None = unknown, [] = explicitly not authorized anywhere
    work_authorization: Optional[List[ShortStr]] = Field(default=None, max_length=20)
    requires_sponsorship: Optional[bool] = None
    summary: Optional[Annotated[str, StringConstraints(max_length=2000)]] = None  # untrusted free text


class JobDescription(_Strict):
    job_id: ShortStr
    title: ShortStr
    description: Optional[Annotated[str, StringConstraints(max_length=5000)]] = None  # untrusted free text
    mandatory_skills: List[ShortStr] = Field(default_factory=list, max_length=50)
    preferred_skills: List[ShortStr] = Field(default_factory=list, max_length=50)
    min_experience_years: Optional[Years] = None
    max_experience_years: Optional[Years] = None
    location: Optional[ShortStr] = None
    remote_allowed: bool = False
    min_education: Optional[ShortStr] = None
    max_notice_period_days: Optional[Annotated[int, Field(ge=0, le=730)]] = None
    work_authorization_required_in: Optional[ShortStr] = None
    employment_restrictions: List[ShortStr] = Field(default_factory=list, max_length=20)


class EvaluationRequest(_Strict):
    candidate: CandidateProfile
    job: JobDescription


CheckStatus = Literal["PASS", "FAIL", "UNRESOLVED"]
Decision = Literal["ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_REVIEW"]


class CheckResult(BaseModel):
    name: str
    status: CheckStatus
    detail: str


class StageTrace(BaseModel):
    stage: str
    status: str


class EvaluationResponse(BaseModel):
    evaluation_id: str
    candidate_id: str
    job_id: str
    decision: Decision
    confidence: float
    confidence_method: str
    match_score: float
    reasons: List[str]
    missing_qualifications: List[str]
    unresolved_information: List[str]
    checks: List[CheckResult]
    security_flags: List[str]
    workflow: List[StageTrace]
