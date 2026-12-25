"""Topics: how stored facts are categorised in the vector store (docs/21 §2.4).

Every fact carries one `topic` in its Mem0 record. It is derived here, by the
local embedder, from the fact's own words: no model call, nothing the client or
the agent can set, and never an authorization input. `fact_type` (01 §5.1)
stays what it was, the closed list of what may be remembered at all; a topic
only says what an admitted fact is about, so retrieval can tell that "What can
I cook tonight?" concerns food.

`relevance` scores a fact for a request from two things, each measured against
what is ordinary for that request:

* the fact's similarity, less the request's mean similarity to a few
  unremarkable sentences (short requests are close to everything);
* the topic's similarity, less the request's mean similarity to all topics.

There is no topic for feelings, health or relationships (EMO-002). The topic is
a label, not a guard: the write gate decides what is stored.

Changing `TOPICS` or `_BACKGROUND` changes scores: raise `TOPICS_VERSION`, so
that stored facts are filed again at the next start, and measure
`memory.mem0.min_relevance` again.
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import Callable, Mapping, Sequence

from shared.schemas.enums import MemoryTopic

TOPICS_VERSION = 1

TOPICS: Mapping[MemoryTopic, str] = MappingProxyType({
    MemoryTopic.ANSWER_STYLE: "how answers should be written: units, formats, length, spelling, tone, wording",
    MemoryTopic.FOOD: "food, diet, cooking, recipes, restaurants, groceries, eating and drinking",
    MemoryTopic.FITNESS: "exercise, sport, training, running, cycling, gym",
    MemoryTopic.WORK: "work, job, projects, colleagues, meetings, clients, reports, documents",
    MemoryTopic.STUDY: "study, courses, exams, thesis, lessons, learning a subject or a language",
    MemoryTopic.TECH: (
        "software, programming languages, code, databases, computers, operating systems, apps, settings"
    ),
    MemoryTopic.TRAVEL: "travel, trips, flights, trains, hotels, commuting, places to visit",
    MemoryTopic.MONEY: "money, budget, savings, prices, shopping, buying, bills",
    MemoryTopic.HOME: "home, household chores, garden, plants, pets, repairs",
    MemoryTopic.LEISURE: "hobbies, playing music and instruments, films, games, books, photography, art",
    MemoryTopic.SCHEDULE: "times of day, calendar, appointments, reminders, routines, days of the week",
})

_BACKGROUND = (
    "The user owns a blue bag.", "The user lives in a flat.", "The user once visited a museum.",
    "The user has a sister.", "The user likes the sea.", "The user bought a chair.",
    "The user wears glasses.", "The user has an old radio.", "The user signed a form.",
    "The user met a neighbour.", "The user keeps a diary.", "The user drinks water.",
)
_SUBJECT = re.compile(r"^the user (?:is |has |was )?", re.IGNORECASE)

Vector = Sequence[float]


def _dot(a: Vector, b: Vector) -> float:
    return sum(x * y for x, y in zip(a, b))


def _mean(vectors: Sequence[Vector]) -> list[float]:
    return [sum(column) / len(vectors) for column in zip(*vectors)]


class TopicIndex:
    """The topics, embedded once. `embed_many` returns unit vectors."""

    def __init__(self, embed_many: Callable[[Sequence[str]], list[list[float]]]) -> None:
        self._embed_many = embed_many
        vectors = embed_many([*TOPICS.values(), *_BACKGROUND])
        self._topics = dict(zip(TOPICS, vectors))
        self._topic_mean = _mean(vectors[: len(TOPICS)])
        self._background = _mean(vectors[len(TOPICS):])

    def file(self, contents: Sequence[str]) -> list[MemoryTopic]:
        """The topic of each fact. "The user" is left out: every fact says it."""

        vectors = self._embed_many([_SUBJECT.sub("", c.strip()).rstrip(".") or c for c in contents])
        return [max(self._topics, key=lambda topic: _dot(self._topics[topic], v)) for v in vectors]

    def request(self, vector: Vector) -> "RequestTopics":
        mean = _dot(vector, self._topic_mean)
        return RequestTopics(
            background=_dot(vector, self._background),
            lift={topic: _dot(vector, v) - mean for topic, v in self._topics.items()},
        )


class RequestTopics:
    """One request, seen against the topics."""

    def __init__(self, *, background: float, lift: Mapping[MemoryTopic, float]) -> None:
        self._background = background
        self._lift = lift

    def nearest(self, count: int) -> list[MemoryTopic]:
        return sorted(self._lift, key=lambda topic: self._lift[topic], reverse=True)[:count]

    def relevance(self, similarity: float, topic: MemoryTopic | None) -> float:
        """0 to 1; 0.5 is no closer than an ordinary fact on an ordinary topic."""

        above = similarity - self._background + (self._lift[topic] if topic is not None else 0.0)
        return min(1.0, max(0.0, 0.5 + above / 2))


__all__ = ["RequestTopics", "TOPICS", "TOPICS_VERSION", "TopicIndex"]
