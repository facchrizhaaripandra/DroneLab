"""Requests the gateway forwards: the simulator and tools never call B or C directly."""

from fastapi import APIRouter, Request

from app.models.contract import (
    CommandRequest,
    DecideRequest,
    DetectRequest,
    DetectResponse,
    PlanRequest,
    PlanResponse,
)
from app.plan_limits import complete_command_context, complete_plan_request, script_warnings

router = APIRouter(prefix="/api/v1", tags=["ai"])


@router.post("/detect", response_model=DetectResponse)
async def detect(body: DetectRequest, request: Request):
    return await request.app.state.detector.detect(body.image, body.camera_pose)


@router.post("/command")
async def command(body: CommandRequest, request: Request) -> dict:
    payload = complete_command_context(request.app.state.repo, body.model_dump())
    reply = await request.app.state.detector.command(payload)
    return {**reply, "api_version": "1"}


@router.post("/decide")
async def decide(body: DecideRequest, request: Request) -> dict:
    reply = await request.app.state.detector.decide(body.model_dump())
    return {**reply, "api_version": "1"}


@router.post("/plan", response_model=PlanResponse, response_model_exclude_unset=True)
async def plan(body: PlanRequest, request: Request):
    """Adds the stored world and the simulator's limits, asks the planner, checks its DSL script."""
    payload = complete_plan_request(request.app.state.repo, body.model_dump())
    reply = await request.app.state.planner.plan(payload)
    problems = script_warnings(reply, payload["params"]["limits"]["bounds"])
    if problems:  # assigning marks the field as set, so it is sent even when the planner had none
        reply.warnings = [*reply.warnings, *problems]
    return reply
