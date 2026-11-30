"""LangGraph topology; stage implementations and routing are supplied by the worker.

This module is intentionally not mounted as an API or a worker by itself.
"""
from langgraph.graph import END, START, StateGraph

from app.external_context.contracts import PAPER, ENRICHED
from .contracts import ReviewState, validate_state


STAGES = ('validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense',
          'retrieve_lexical', 'fuse', 'rerank', 'select_context', 'bind_draft',
          'extract_evidence', 'check_overlap', 'reconcile_evidence', 'draft_answer',
          'verify_citations', 'repair', 'recheck', 'finalize')


ALL_STAGES = (STAGES[0], 'query_open_targets', *STAGES[1:])


def stages_for(profile):
    if profile == ENRICHED:
        return ALL_STAGES
    if profile == PAPER:
        return STAGES
    raise ValueError('Unknown review profile')


def build_graph(node_factory, checkpointer, *, route=None, interrupt_after=None, profile_id=PAPER):
    """Compile the real parallel graph; routing decisions belong to durable adapters."""
    builder = StateGraph(ReviewState)
    for name in stages_for(profile_id):
        stage = node_factory(name)
        def checked(state, stage=stage):
            validate_state(state)
            result = stage(state)
            if not isinstance(result, dict):
                raise ValueError('Stage must return references')
            validate_state({**state, **result})
            return result
        builder.add_node(name, checked)
    builder.add_edge(START, 'validate_scope')
    if profile_id == ENRICHED:
        builder.add_edge('validate_scope', 'query_open_targets')
        builder.add_edge('query_open_targets', 'normalize_query')
    else:
        builder.add_edge('validate_scope', 'normalize_query')
    for first, second in [('normalize_query','prepare_retrieval'),
                          ('fuse','rerank'), ('rerank','select_context'), ('bind_draft','extract_evidence'),
                          ('check_overlap','reconcile_evidence'), ('reconcile_evidence','draft_answer'),
                          ('draft_answer','verify_citations'), ('repair','recheck'), ('recheck','finalize')]:
        builder.add_edge(first, second)
    builder.add_edge('prepare_retrieval', 'retrieve_dense')
    builder.add_edge('prepare_retrieval', 'retrieve_lexical')
    builder.add_edge(['retrieve_dense', 'retrieve_lexical'], 'fuse')
    route = route or (lambda stage, state: {'select_context':'bind_draft', 'extract_evidence':'check_overlap',
                                            'verify_citations':'finalize'}[stage])
    for stage, targets in [('select_context',['bind_draft','finalize']),
                           ('extract_evidence',['check_overlap','finalize']),
                           ('verify_citations',['repair','finalize'])]:
        builder.add_conditional_edges(stage, lambda state, stage=stage: route(stage, state), targets)
    builder.add_edge('finalize', END)
    return builder.compile(checkpointer=checkpointer, interrupt_after=interrupt_after)
