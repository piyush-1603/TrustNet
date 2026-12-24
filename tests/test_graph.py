"""The trust map shows what the engine computed, for any network."""
import re

from trust_helpers import network, project

from trustnet.graph import trust_map_svg
from trustnet.simulate import generate
from trustnet.trust import trust_map


def test_every_project_is_drawn_once_and_the_table_repeats_the_numbers():
    net, _ = generate(seed=42)
    trusted, html = trust_map(net, "proj-01"), trust_map_svg(net, "proj-01")
    assert html.count("<title>") == len(net.projects)
    assert html.count("not trusted, ") == len(net.projects) - len(trusted)
    for pid, (trust, path) in trusted.items():
        assert f"<td>{trust:.2f}</td><td>{' &gt; '.join(path)}</td>" in html


def test_projects_that_do_not_count_are_split_by_reason():
    net = network(project("V", trusts={"A": 1, "W": 0.1}), project("A"), project("W"), project("X", trusts={"V": 1}))
    html = trust_map_svg(net, "V")
    assert "W (W): not trusted, too far or too weak" in html and "X (X): not trusted, no chain of trust leads here" in html


def test_a_path_that_differs_from_its_parents_path_is_still_drawn():
    # B is best reached directly over 1 hop at 0.5, but E's only 2-hop route also runs through B.
    net = network(project("V", trusts={"A": 1, "B": 0.55}), project("A", trusts={"B": 1}), project("B", trusts={"E": 1}), project("E"))
    html = trust_map_svg(net, "V")
    assert html.count("<path") == 3 and "nan" not in html


def test_names_are_escaped_and_long_ones_shortened():
    evil = project("evil")
    evil.name = "<script>alert(1)</script>" * 3
    html = trust_map_svg(network(project("V", trusts={"evil": 1}), evil), "V")
    assert "<script" not in html and "…" in html


def test_edge_cases():
    assert trust_map_svg(network(project("V")), "nobody") == ""
    alone = trust_map_svg(network(project("V")), "V")
    assert "0 trusted projects, 0 not counted" in alone and re.search(r'viewBox="0 0 \d+ \d+"', alone)
    missing = trust_map_svg(network(project("V", trusts={"gone": 1})), "V")  # trusted, but its file is absent
    assert "gone" in missing
