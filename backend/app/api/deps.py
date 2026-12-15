from typing import Annotated

from fastapi import Depends, Request

from app.agent.runs import Runs


def get_runs(request: Request) -> Runs:
    return request.app.state.runs


AgentRuns = Annotated[Runs, Depends(get_runs)]
