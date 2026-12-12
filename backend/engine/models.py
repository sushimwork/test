"""Strict Pydantic v2 request/response schemas for AdversaryForge."""
from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

ProblemType = Literal["array", "graph", "knapsack"]
Language = Literal["cpp", "python"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Constraints(Strict):
    n_min: int = Field(1, ge=1, le=100000)
    n_max: int = Field(100, ge=1, le=100000)
    val_min: int = Field(-10**9, ge=-10**18, le=10**18)
    val_max: int = Field(10**9, ge=-10**18, le=10**18)
    m_max: int = Field(0, ge=0, le=200000)
    w_min: int = Field(1, ge=0, le=10**9)
    w_max: int = Field(500, ge=0, le=10**9)
    allow_negative: bool = True
    allow_duplicates: bool = True
    connected_only: bool = False
    stress_max_n: Optional[int] = Field(None, ge=1, le=100000)

    @model_validator(mode="after")
    def _check_ranges(self) -> "Constraints":
        if self.n_max < self.n_min:
            raise ValueError("n_max must be >= n_min")
        if self.val_max < self.val_min:
            raise ValueError("val_max must be >= val_min")
        if self.w_max < self.w_min:
            raise ValueError("w_max must be >= w_min")
        return self


class CodeSpec(Strict):
    language: Language
    code: str = Field(..., max_length=200000)


class CandidateSpec(Strict):
    id: str = Field(..., min_length=1, max_length=40)
    name: str = Field("", max_length=120)
    language: Language
    misconception: str = Field("", max_length=400)
    code: str = Field(..., max_length=200000)


# ---------------------------------------------------------------- requests
class AnalyzeRequest(Strict):
    language: Language
    code: str = Field(..., max_length=200000)
    problem_type: ProblemType


class RunRequest(Strict):
    problem_type: ProblemType
    constraints: Constraints
    intended: CodeSpec
    candidates: List[CandidateSpec] = Field(..., max_length=8)
    timeout_s: float = Field(1.0, ge=0.1, le=5.0)


class MinimizeRequest(Strict):
    problem_type: ProblemType
    constraints: Constraints
    intended: CodeSpec
    candidate: CandidateSpec
    failing_input: str = Field(..., max_length=3_000_000)
    timeout_s: float = Field(1.0, ge=0.1, le=5.0)


class StressRequest(Strict):
    problem_type: ProblemType
    constraints: Constraints
    intended: CodeSpec
    candidates: List[CandidateSpec] = Field(..., max_length=8)
    timeout_s: float = Field(1.5, ge=0.1, le=5.0)


class ExportTest(Strict):
    name: str
    input: str
    expected_output: str = ""
    targeted_misconception: str = ""
    explanation: str = ""


class ExportRequest(Strict):
    tests: List[ExportTest] = Field(..., max_length=200)
    report_markdown: str = Field("", max_length=2_000_000)


# --------------------------------------------------------------- responses
class MisconceptionModel(Strict):
    name: str
    category: str
    flaw: str
    recommended_strategies: List[str]
    likelihood: str = "medium"
    evidence: List[str] = []


class AnalyzeResponse(Strict):
    assumptions: List[str]
    modeled_misconceptions: List[MisconceptionModel]
    recommended_strategies: List[str]
    features: List[str] = []


class TestCase(Strict):
    __test__ = False  # not a pytest class
    id: str
    name: str
    input: str
    expected_output: str
    targeted_misconception: str
    explanation: str
    constraint_valid: bool
    constraint_note: str
    n: int = 0
    chars: int = 0
    intended_verdict: str = "OK"
    intended_ms: float = 0.0


class CellResult(Strict):
    verdict: str
    runtime_ms: float
    output: str
    error: str
    killed: bool


class RunResponse(Strict):
    tests: List[TestCase]
    matrix: Dict[str, Dict[str, CellResult]]
    report: Dict[str, object]


class MinimizeStep(Strict):
    step: int
    size_metric: int
    char_len: int
    input_text: str
    intended_out: str
    candidate_out: str
    note: str = ""


class MinimizeResponse(Strict):
    original_input: str
    minimized_input: str
    original_chars: int
    minimized_chars: int
    reduction_pct: float
    constraint_valid: bool
    constraint_note: str = ""
    failure_kind: str = ""
    evaluations: int = 0
    steps: List[MinimizeStep]


class StressCandidate(Strict):
    ms: float
    verdict: str


class StressPoint(Strict):
    n: int
    chars: int = 0
    intended_ms: float
    intended_verdict: str
    candidates: Dict[str, StressCandidate]


class StressResponse(Strict):
    points: List[StressPoint]
