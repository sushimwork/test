"""AdversaryForge FastAPI app: JSON API + zero-build static frontend (same origin)."""
from __future__ import annotations

import asyncio
import io
import os
import shutil
import zipfile
from typing import Any, Dict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .engine import analyzer, minimizer, presets, runner
from .engine.models import (
    AnalyzeRequest, AnalyzeResponse, ExportRequest, MinimizeRequest, MinimizeResponse,
    RunRequest, RunResponse, StressRequest, StressResponse,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

app = FastAPI(title="AdversaryForge", version="1.0.0")
_sem = asyncio.Semaphore(2)  # cap concurrent executions so public traffic cannot overload CPU/RAM


def _dump(obj: Any) -> Dict[str, Any]:
    return obj.model_dump()


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "gpp": shutil.which("g++") is not None, "python": True}


@app.get("/api/presets")
def get_presets() -> Any:
    return presets.get_presets()


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze(req: AnalyzeRequest) -> Any:
    return analyzer.analyze(req.language, req.code, req.problem_type)


@app.post("/api/run", response_model=RunResponse)
async def run(req: RunRequest) -> Any:
    async with _sem:
        try:
            result = await asyncio.to_thread(
                runner.run_suite, req.problem_type, req.constraints, _dump(req.intended),
                [_dump(c) for c in req.candidates], req.timeout_s)
        except runner.ForgeError as e:
            raise HTTPException(status_code=422, detail=str(e))
    return {"tests": result["tests"], "matrix": result["matrix"],
            "report": {**result["report"], "analysis": result["analysis"],
                       "markdown": runner.build_markdown(req.problem_type, result, [_dump(c) for c in req.candidates])}}


@app.post("/api/minimize", response_model=MinimizeResponse)
async def minimize(req: MinimizeRequest) -> Any:
    async with _sem:
        try:
            return await asyncio.to_thread(
                minimizer.minimize, req.problem_type, req.constraints, _dump(req.intended),
                _dump(req.candidate), req.failing_input, req.timeout_s)
        except runner.ForgeError as e:
            raise HTTPException(status_code=422, detail=str(e))


@app.post("/api/stress", response_model=StressResponse)
async def stress(req: StressRequest) -> Any:
    async with _sem:
        try:
            return await asyncio.to_thread(
                runner.run_stress, req.problem_type, req.constraints, _dump(req.intended),
                [_dump(c) for c in req.candidates], req.timeout_s)
        except runner.ForgeError as e:
            raise HTTPException(status_code=422, detail=str(e))


@app.post("/api/export-zip")
def export_zip(req: ExportRequest) -> Response:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, t in enumerate(req.tests, start=1):
            zf.writestr(f"tests/{i:02d}.in", t.input)
            zf.writestr(f"tests/{i:02d}.out", t.expected_output.strip() + "\n")
        index = ["# Test index", ""]
        for i, t in enumerate(req.tests, start=1):
            index.append(f"- {i:02d}: {t.name} | targets: {t.targeted_misconception} | {t.explanation}")
        zf.writestr("tests/INDEX.md", "\n".join(index) + "\n")
        zf.writestr("AUDIT_REPORT.md", req.report_markdown or "# AdversaryForge Audit Report\n")
    return Response(
        content=buf.getvalue(), media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="adversaryforge_suite.zip"'})


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
