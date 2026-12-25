"""The relevance cut-off (docs/21 §2.4), on the real embedder and Mem0 store.

A store always has a nearest fact. A task is given one only if it is actually
close to the request, so an unrelated task holds nothing private and its web
reads need no approval. The sentences are a sample, not a proof: the scores of
needed and unneeded facts overlap, which is why the value is configuration.
"""

from __future__ import annotations

import pytest

from server.config.schema import Mem0SectionConfig
from tests.memory.test_memory_runtime_real import MEM, context_of, remember
from tests.runtime.conftest import final

pytestmark = pytest.mark.asyncio

FACTS = [
    "The user prefers metric units.",
    "The user is working towards running a marathon in May.",
    "The user uses PostgreSQL for their projects.",
    "The user is learning Spanish.",
]
DEFAULT = {"memory": {"mem0": {"min_relevance": Mem0SectionConfig().min_relevance}}}


async def seeded(stack, config=None):
    h = await stack(config=config)
    alice = await h.user("alice")
    await h.shared_graph(alice, await h.user("bob"))  # forming a memory needs a graph
    for text in FACTS:
        await remember(h, alice, text)
    return h, alice


@pytest.mark.parametrize("request_text, fact", [
    ("How far is 10 miles? Give it in my usual units", FACTS[0]),
    ("Plan my training runs for next week", FACTS[1]),
    ("Write a SQL migration for the orders table", FACTS[2]),
])
async def test_a_task_gets_the_fact_it_needs_and_no_other(stack, request_text, fact):
    h, alice = await seeded(stack, DEFAULT)
    h.model.push(final())
    await h.submit(alice, request_text)
    context = context_of(h.model)
    assert [text for text in FACTS if text in context] == [fact]


@pytest.mark.parametrize("request_text", [
    "What is the capital of France?", "What is 17 times 23?", "Delete the file old.txt",
])
async def test_an_unrelated_task_gets_no_memory(stack, request_text):
    h, alice = await seeded(stack, DEFAULT)
    h.model.push(final())
    await h.submit(alice, request_text)
    assert not any(text in h.model.all_text() for text in FACTS)


async def test_without_the_cut_off_the_nearest_fact_is_always_given(stack):
    h, alice = await seeded(stack)
    h.model.push(final())
    await h.submit(alice, "What is the capital of France?")
    assert any(text in context_of(h.model) for text in FACTS)


async def test_the_owners_own_search_is_not_cut_off(stack):
    h, alice = await seeded(stack, DEFAULT)
    found = await h.client.get(MEM, params={"query": "capital of France"}, headers=alice.auth)
    assert found.status_code == 200 and len(found.json()["items"]) == len(FACTS)
