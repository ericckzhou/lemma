"""The context window: an advertised window is used unless a configured limit is smaller."""

from functools import partial

import anyio
import pytest
from conftest import FakeModel, answer, finding

from lemma.config import DEFAULT_CONTEXT_BUDGET, Limits
from lemma.inference import ProviderCapacity
from lemma.loop import investigate


def effective_window(ws, *, advertised=None, configured=None, **limits):
    class Model(FakeModel):
        context_window = configured

        async def discover_capacity(self, deadline):
            return ProviderCapacity(context_window=advertised)

    events = []
    model = Model(answer(finding(status="insufficient", evidence=[])))
    anyio.run(partial(investigate, ["Synthetic question"], ws, model, Limits(**limits), events.append))
    return next(e for e in events if e["event"] == "start")["effective_context_window"]


@pytest.mark.parametrize("advertised, configured, budget, expected", [
    (262_144, None, None, 262_144),                  # no limit set: the advertised window, not 100k
    (262_144, None, 50_000, 50_000),                 # an explicit budget is always a cap
    (262_144, 120_000, None, 120_000),               # so is a configured context_window
    (32_000, 120_000, 200_000, 32_000),              # the server's smaller window wins
    (None, None, None, DEFAULT_CONTEXT_BUDGET),      # nothing known: the old default
])
def test_effective_window(ws, advertised, configured, budget, expected):
    limits = {} if budget is None else {"context_budget": budget}
    assert effective_window(ws, advertised=advertised, configured=configured, **limits) == expected
