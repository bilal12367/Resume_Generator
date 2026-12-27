from typing import Any, Optional

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from workflow.ats_generator_workflow.graph.job_pipeline import job_pipeline
from workflow.ats_generator_workflow.graph.routers import (
    route_after_data_adapter,
    route_after_process_job_ids,
    route_after_selection,
)
from workflow.ats_generator_workflow.nodes import (
    DataAdapter,
    ProcessJobIds,
    SelectRelevantJobs,
)
from workflow.ats_generator_workflow.state import AtsGraphState

wf = StateGraph(AtsGraphState)
wf.add_node("data_adapter", DataAdapter())
wf.add_node("process_job_ids", ProcessJobIds())
wf.add_node("select_relevant_jobs", SelectRelevantJobs())
wf.add_node("job_pipeline", job_pipeline)

wf.add_edge(START, "data_adapter")
wf.add_conditional_edges(
    "data_adapter",
    route_after_data_adapter,
    {"process_job_ids": "process_job_ids", END: END},
)
wf.add_conditional_edges(
    "process_job_ids",
    route_after_process_job_ids,
    {"select_relevant_jobs": "select_relevant_jobs", END: END},
)
wf.add_conditional_edges(
    "select_relevant_jobs",
    route_after_selection,
    {"job_pipeline": "job_pipeline", END: END},
)
wf.add_edge("job_pipeline", END)


def build_app(checkpointer: Optional[Any] = None):
    """Compiles the root workflow with an optional LangGraph checkpointer for HITL."""
    return wf.compile(checkpointer=checkpointer)


app = build_app(checkpointer=InMemorySaver())
