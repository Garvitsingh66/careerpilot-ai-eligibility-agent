"""REST API. Run: uvicorn app.main:app --reload   |  Docs: /docs"""
import re
from collections import OrderedDict

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .models import EvaluationRequest, EvaluationResponse
from .pipeline import run_pipeline

MAX_BODY_BYTES = 200_000
MAX_STORED = 10_000
USER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

app = FastAPI(
    title="CareerPilot Job Eligibility Agent",
    version="1.0.0",
    description="Deterministic, explainable candidate-vs-job eligibility. Synthetic data only. "
                "`X-User-Id` is a stand-in for real authentication.",
)
_store: "OrderedDict[str, tuple[str, EvaluationResponse]]" = OrderedDict()


@app.middleware("http")
async def limit_body(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "payload too large"}, status_code=413)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    # Never echo the submitted input back (could contain sensitive data or injected text).
    errs = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse({"detail": "invalid request", "errors": errs}, status_code=422)


def _user(x_user_id):
    if not x_user_id or not USER_RE.match(x_user_id):
        raise HTTPException(401, "valid X-User-Id header required")
    return x_user_id


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/evaluate", response_model=EvaluationResponse, summary="Evaluate one candidate against one job")
def evaluate(req: EvaluationRequest, x_user_id: str = Header(default=None)):
    owner = _user(x_user_id)
    result = run_pipeline(req.candidate, req.job)
    _store[result.evaluation_id] = (owner, result)
    while len(_store) > MAX_STORED:
        _store.popitem(last=False)
    return result


@app.get("/v1/evaluations/{evaluation_id}", response_model=EvaluationResponse, summary="Fetch your stored evaluation")
def get_evaluation(evaluation_id: str, x_user_id: str = Header(default=None)):
    owner = _user(x_user_id)
    item = _store.get(evaluation_id)
    if not item or item[0] != owner:  # 404 for both: don't reveal other users' IDs
        raise HTTPException(404, "evaluation not found")
    return item[1]
