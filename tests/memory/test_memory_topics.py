"""Topics on stored facts (docs/21 §2.4), on the real embedder and Mem0 store:
how facts are filed, that filing follows the text, and that it never widens whose
facts a search sees."""

from __future__ import annotations

import uuid

import pytest

from server.memory.mem0_provider import _POOL, _similarity, build_mem0_provider
from server.memory.topics import TOPICS, TOPICS_VERSION
from shared.schemas.enums import MemoryTopic, Visibility
from tests.memory.conftest import mem0_section
from tests.memory.test_mem0_provider import A, B, G, H, fact, mirrors
from tests.memory.test_memory_runtime_real import MEM

pytestmark = pytest.mark.asyncio


def topic_of(provider, record_id) -> dict:
    return provider.mem0.vector_store.collection.get(ids=[str(record_id)])["metadatas"][0]


async def search(provider, query, *, owner=A, graphs=frozenset(), limit=5):
    return await provider.search(query=query, owner_user_id=owner, readable_graph_ids=frozenset(graphs), limit=limit)


async def test_every_topic_is_described():
    assert set(TOPICS) == set(MemoryTopic)


@pytest.mark.parametrize("text, topic", [
    ("The user is vegetarian.", MemoryTopic.FOOD),
    ("The user is training for a marathon.", MemoryTopic.FITNESS),
    ("The user uses PostgreSQL for their projects.", MemoryTopic.TECH),
    ("The user prefers window seats on flights.", MemoryTopic.TRAVEL),
    ("The user keeps a monthly budget.", MemoryTopic.MONEY),
])
async def test_a_fact_is_filed_by_what_it_says(mem0_provider, text, topic):
    fact_id = await mem0_provider.add(fact(A, text))
    assert (await mem0_provider.get(fact_id)).topic is topic


async def test_a_topic_given_by_the_caller_is_ignored(mem0_provider):
    given = fact(A, "The user is vegetarian.").model_copy(update={"topic": MemoryTopic.TRAVEL})
    assert (await mem0_provider.get(await mem0_provider.add(given))).topic is MemoryTopic.FOOD


async def test_the_topic_finds_a_fact_whose_words_are_not_close(mem0_provider):
    """What topics are for: "dinner recipe" shares no word with "vegetarian"."""

    vegetarian = await mem0_provider.add(fact(A, "The user is vegetarian."))
    for text in ("The user prefers short answers.", "The user is learning Spanish.", "The user uses PostgreSQL for work."):
        await mem0_provider.add(fact(A, text))
    best = (await search(mem0_provider, "Suggest a dinner recipe"))[0]
    assert best.fact_id == str(vegetarian) and best.score >= mem0_section(mem0_provider.path).min_relevance


async def test_a_correction_and_a_mirror_carry_the_topic_of_the_current_text(mem0_provider):
    fact_id = await mem0_provider.add(fact(A, "The user is vegetarian."))
    await mem0_provider.set_visibility(fact_id, Visibility.GRAPH)
    assert mirrors(mem0_provider, fact_id)[0].payload["topic"] == "food"
    await mem0_provider.update_content(fact_id, "The user is training for a marathon.")
    assert (await mem0_provider.get(fact_id)).topic is MemoryTopic.FITNESS
    assert mirrors(mem0_provider, fact_id)[0].payload["topic"] == "fitness"


async def test_facts_stored_before_topics_are_filed_at_the_next_start(mem0_provider, tmp_path):
    fact_id = await mem0_provider.add(fact(A, "The user is vegetarian."))
    before = topic_of(mem0_provider, fact_id)
    collection = mem0_provider.mem0.vector_store.collection
    collection.update(ids=[str(fact_id)], metadatas=[{"topic": None, "topic_version": None}])
    assert "topic" not in topic_of(mem0_provider, fact_id)
    assert (await mem0_provider.get(fact_id)).topic is None

    reopened = build_mem0_provider(mem0_section(tmp_path))
    assert topic_of(reopened, fact_id) == before and before["topic_version"] == TOPICS_VERSION
    assert reopened.file_unfiled() == 0


async def test_topics_never_show_another_owners_or_graphs_facts(mem0_provider, monkeypatch):
    """The topic search carries the whole visibility filter, also when a scope is
    larger than one read."""

    collection = mem0_provider.mem0.vector_store.collection
    own = await mem0_provider.add(fact(A, "The user is vegetarian."))
    private = await mem0_provider.add(fact(B, "The user is vegan and cooks every day."))
    elsewhere = await mem0_provider.add(fact(B, "The user cooks dinner for the team.", graph=H))
    await mem0_provider.set_visibility(elsewhere, Visibility.GRAPH)
    row = collection.get(ids=[str(own)], include=["metadatas", "embeddings"])
    many = _POOL + 5  # A's own scope holds more than one read returns
    collection.add(ids=[str(uuid.uuid4()) for _ in range(many)], embeddings=[row["embeddings"][0]] * many,
                   metadatas=[{**row["metadatas"][0], "data": f"The user is vegetarian, note {n}."}
                              for n in range(many)])
    asked, real = [], mem0_provider.mem0.search

    def spy(query, **kwargs):
        asked.append(kwargs["filters"])
        return real(query, **kwargs)

    monkeypatch.setattr(mem0_provider.mem0, "search", spy)
    found = {c.fact_id for c in await search(mem0_provider, "Suggest a dinner recipe", graphs={G}, limit=50)}
    assert len(found) == 50 and not found & {str(private), str(elsewhere)}
    mine = {"user_id": f"owner:{A}", "jarvis_kind": "fact", "owner_user_id": str(A)}
    shared = {"user_id": f"graph:{G}", "jarvis_kind": "mirror", "visibility": "graph", "graph_id": str(G)}
    assert [{k: v for k, v in f.items() if k != "topic"} for f in asked] == [mine, mine, shared]
    assert "topic" in asked[1]
    assert str(elsewhere) in {c.fact_id for c in await search(mem0_provider, "Suggest a dinner recipe", graphs={H},
                                                             limit=200)}


async def test_similarity_reads_mem0s_score_correctly(mem0_provider):
    await mem0_provider.add(fact(A, "The user is vegetarian."))
    embed = mem0_provider.mem0.embedding_model.embed
    query = "Suggest a dinner recipe"
    cosine = sum(x * y for x, y in zip(embed(query), embed("The user is vegetarian.")))
    item = mem0_provider.mem0.search(query, top_k=1, threshold=0.0, filters={"user_id": f"owner:{A}"})["results"][0]
    assert _similarity(item["score"]) == pytest.approx(cosine, abs=1e-4)


async def test_the_api_shows_the_topic_and_does_not_take_one(stack):
    h = await stack()
    alice = await h.user("alice")
    await h.shared_graph(alice, await h.user("bob"))
    body = {"fact_type": "preference", "content": "The user is vegetarian."}
    created = await h.client.post(MEM, json=body, headers=alice.auth)
    assert created.status_code == 201 and created.json()["topic"] == "food"
    refused = await h.client.post(MEM, json={**body, "topic": "travel"}, headers=alice.auth)
    assert refused.status_code == 422 or refused.json()["topic"] == "food"
