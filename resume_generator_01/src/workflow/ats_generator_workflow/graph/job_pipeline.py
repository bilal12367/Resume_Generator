from langgraph.graph import END, START, StateGraph

from workflow.ats_generator_workflow.graph.routers import fanout_job_ids
from workflow.ats_generator_workflow.nodes import (
    Ats_Generator,
    ConvergeJobBatch,
    LLM_Job_Summarizer,
    ResumeGenerator,
)
from workflow.ats_generator_workflow.state import (
    AtsWorkerInput,
    AtsWorkerOutput,
    AtsWorkerState,
    JobPipelineInput,
    JobPipelineOutput,
    JobPipelineState,
)

worker_wf = StateGraph(
    AtsWorkerState,
    input_schema=AtsWorkerInput,
    output_schema=AtsWorkerOutput,
)
worker_wf.add_node("llm_summarizer", LLM_Job_Summarizer())
worker_wf.add_node("ats_generation", Ats_Generator())
worker_wf.add_node("resume_generator", ResumeGenerator())

worker_wf.add_edge(START, "llm_summarizer")
worker_wf.add_edge("llm_summarizer", "ats_generation")
worker_wf.add_edge("ats_generation", "resume_generator")
worker_wf.add_edge("resume_generator", END)

job_worker_subgraph = worker_wf.compile()


job_pipeline_wf = StateGraph(
    JobPipelineState,
    input_schema=JobPipelineInput,
    output_schema=JobPipelineOutput,
)
job_pipeline_wf.add_node("job_worker", job_worker_subgraph)
job_pipeline_wf.add_node("cjb", ConvergeJobBatch())

job_pipeline_wf.add_conditional_edges(START, fanout_job_ids, ["job_worker"])
job_pipeline_wf.add_edge("job_worker", "cjb")
job_pipeline_wf.add_edge("cjb", END)

job_pipeline = job_pipeline_wf.compile()
