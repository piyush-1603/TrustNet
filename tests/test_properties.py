"""Rules that must hold for every network, checked on random ones (always the same ones: the seed is fixed)."""
from copy import deepcopy
from random import Random

import pytest
from trust_helpers import NOW, denounce, network, project

from trustnet.models import Trust, Vouch
from trustnet.trust import evaluate_author, trust_map

RANK = {"HOLD": 0, "PROVISIONAL": 1, "ACCEPT": 2}
FRESH = "2026-10-20T00:00:00Z"


def random_network(rng):
    names = ["V"] + [f"p{i}" for i in range(rng.randint(1, 7))]
    projects = []
    for name in names:
        p = project(name, trusts={other: rng.choice([.3, .45, .6, .8, .9, 1]) for other in names if other != name and rng.random() < .35},
                    denounces=[denounce("x", evidence=rng.choice(["https://example.test/e", None]))] if rng.random() < .2 else [])
        if rng.random() < .35:
            p.vouches.append(Vouch("x", rng.choice([None, "2023-01-01T00:00:00Z", "2026-09-01T00:00:00Z"])))
        if rng.random() < .2:
            p.vouches.append(Vouch("bot", None))
        projects.append(p)
    return network(*projects)


@pytest.mark.parametrize("seed", range(4))
def test_rules_that_hold_for_every_network(seed):
    rng = Random(seed)
    for _ in range(150):
        net, flagged = random_network(rng), rng.choice([frozenset(), frozenset({"bot"})])

        def judge(change=lambda n: None, handle="x"):
            other = deepcopy(net)
            change(other)
            return evaluate_author(other, "V", handle, now=NOW, flagged_handles=flagged)

        plain, somebody = judge(), rng.choice(sorted(net.projects))
        assert 0 <= plain.belief <= 1 and 0 <= plain.disbelief <= 1
        assert judge(handle="@X").decision == plain.decision

        def stranger(n):
            n.projects["evil"] = project("evil", trusts={"V": 1}, vouches=["x"], denounces=[denounce("x")])
        assert (judge(stranger).belief, judge(stranger).disbelief) == (plain.belief, plain.disbelief)

        def one_denounce_more(n):
            n.projects[somebody].denounces.append(denounce("x"))
        assert RANK[judge(one_denounce_more).decision] <= RANK[plain.decision]

        if not net.projects[somebody].denounces and all(v.handle != "x" for v in net.projects[somebody].vouches):
            more = judge(lambda n: n.projects[somebody].vouches.append(Vouch("x", FRESH)))
            assert RANK[more.decision] >= RANK[plain.decision] and more.belief >= plain.belief - 1e-9

        for gate in [pid for pid, (_, path) in trust_map(net, "V").items() if len(path) == 2]:
            def speaks(n, puppets=0):
                n.projects[gate].vouches = [v for v in n.projects[gate].vouches if v.handle != "x"] + [Vouch("x", FRESH)]
                n.projects[gate].denounces = []
                for i in range(puppets):
                    n.projects[f"puppet{i}"] = project(f"puppet{i}", vouches=["x"])
                    n.projects[gate].trusts.append(Trust(f"puppet{i}", 1.0))
            assert judge(lambda n: speaks(n, 4)).belief <= judge(speaks).belief + 1e-9

        for step in plain.next_steps:  # following the advice must work
            for option in step.partition("for example ")[2].split(", "):
                if option:
                    named = option.split(" ")[0]
                    assert judge(lambda n: n.projects[named].vouches.append(Vouch("x", FRESH))).decision == "ACCEPT"
