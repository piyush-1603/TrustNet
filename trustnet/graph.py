"""Draw what one project can see: whom it trusts, through whom, and who counts for nothing.

A plain SVG string with no scripts or libraries. Columns are steps away from the viewer, so labels never
overlap; dot size and line width both show trust. The same numbers are in a table under the drawing.
"""

from html import escape

from .trust import trust_map

COLUMN, ROW, TOP, DOTS = 215, 48, 56, 6  # column width, row height, space for headings, outsiders per row


def _e(value):
    return escape(str(value), quote=True)


def _short(text, limit=20):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _reachable(net, viewer):
    """Every project that some chain of links from the viewer leads to, however long or weak."""
    seen, todo = {viewer}, [viewer]
    while todo:
        project = net.projects.get(todo.pop())
        for edge in project.trusts if project else ():
            if edge.weight > 0 and edge.project not in seen:
                seen.add(edge.project)
                todo.append(edge.project)
    return seen


def _rows(paths):
    """Projects of each column in an order that keeps children next to the project they are reached through."""
    children = {}
    for path in paths.values():
        if len(path) > 1:
            children.setdefault(path[-2], []).append(path[-1])
    columns = {}

    def place(pid, depth):
        columns.setdefault(depth, []).append(pid)
        for child in sorted(children.get(pid, ())):
            place(child, depth + 1)

    place(next(pid for pid, path in paths.items() if len(path) == 1), 0)
    return columns


def trust_map_svg(net, viewer):
    """The drawing and its table as HTML, or '' if the viewer is not in the network."""
    if viewer not in net.projects:
        return ""
    trusted = trust_map(net, viewer)

    def name(pid):
        return net.projects[pid].name if pid in net.projects else pid

    # A best path can run through a project whose own best path is a different one; draw the tree of parents.
    paths = {pid: path for pid, (_, path) in trusted.items()}
    for pid in sorted(paths, key=lambda p: len(paths[p])):
        if len(paths[pid]) > 1:
            paths[pid] = paths[paths[pid][-2]] + [pid]
    columns = _rows(paths)
    reachable = _reachable(net, viewer)
    outside = sorted(pid for pid in net.projects if pid not in trusted)
    groups = [("too far or too weak", [p for p in outside if p in reachable]),
              ("no chain of trust leads here", [p for p in outside if p not in reachable])]

    height = TOP + max(ROW * max(map(len, columns.values())), 190 if outside else 0) + 16
    out_x = 40 + COLUMN * len(columns)
    width = out_x + (230 if outside else 0)
    spot = {}
    for depth, pids in columns.items():
        gap = (height - TOP - 16) / len(pids)
        for i, pid in enumerate(pids):
            spot[pid] = (40 + depth * COLUMN, TOP + gap * (i + 0.5))

    heads = "".join(f'<text class="head" x="{40 + depth * COLUMN}" y="24">'
                    f'{"viewer" if not depth else f"{depth} step" + "s" * (depth > 1) + " away"}</text>' for depth in columns)
    lines, dots = [], []
    for pid, path in paths.items():
        trust = trusted[pid][0]
        x, y = spot[pid]
        if len(path) > 1:
            px, py = spot[path[-2]]
            bend = (x + px) / 2
            lines.append(f'<path d="M{px} {py:.0f}C{bend:.0f} {py:.0f} {bend:.0f} {y:.0f} {x} {y:.0f}" stroke-width="{1 + 5 * trust:.1f}"/>')
        dots.append(f'<g><title>{_e(name(pid))} ({_e(pid)}): trust {trust:.2f}, path {_e(" > ".join(trusted[pid][1]))}</title>'
                    f'<circle class="hit" cx="{x}" cy="{y:.0f}" r="17"/><circle cx="{x}" cy="{y:.0f}" r="{4 + 7 * trust:.1f}"/>'
                    f'<text x="{x + 12}" y="{y - 8:.0f}">{_e(_short(name(pid)))}</text>'
                    f'<text class="value" x="{x + 12}" y="{y + 17:.0f}">{trust:.2f}</text></g>')
    if outside:
        heads += f'<text class="head" x="{out_x}" y="24">not counted</text>'
        y = TOP + 6
        for title, pids in groups:
            if not pids:
                continue
            dots.append(f'<text class="value" x="{out_x}" y="{y}">{len(pids)}: {title}</text>')
            shown = pids[:DOTS * 5]
            for i, pid in enumerate(shown):
                cx, cy = out_x + 8 + 26 * (i % DOTS), y + 20 + 22 * (i // DOTS)
                dots.append(f'<g><title>{_e(name(pid))} ({_e(pid)}): not trusted, {title}</title>'
                            f'<circle class="hit" cx="{cx}" cy="{cy}" r="11"/><circle class="none" cx="{cx}" cy="{cy}" r="5"/></g>')
            y += 20 + 22 * ((len(shown) + DOTS - 1) // DOTS) + 18
        height = max(height, y)
    rows = "".join(f'<tr><td>{_e(name(pid))}</td><td>{trust:.2f}</td><td>{_e(" > ".join(path))}</td></tr>'
                   for pid, (trust, path) in sorted(trusted.items(), key=lambda item: (-item[1][0], item[0])))
    return f'''<div class="map-wrap"><svg class="trust-map" role="img" aria-label="Trust map of {_e(viewer)}: {len(trusted) - 1} trusted projects, {len(outside)} not counted" viewBox="0 0 {width} {height:.0f}" style="min-width:{min(width, 760)}px">
    <g class="edges">{"".join(lines)}</g>{heads}{"".join(dots)}</svg></div>
    <details class="policy-details"><summary>Trust values as a table</summary><div class="table-wrap"><table><thead><tr><th>Project</th><th>Trust</th><th>Path</th></tr></thead><tbody>{rows}</tbody></table></div></details>'''
