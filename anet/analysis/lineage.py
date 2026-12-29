"""Dependency graph utilities: upstream/downstream closure, paths and blast radius."""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


@dataclass
class LineageGraph:
    nodes: dict[str, dict] = field(default_factory=dict)
    up: dict[str, set[str]] = field(default_factory=dict)    # node -> its parents
    down: dict[str, set[str]] = field(default_factory=dict)  # node -> its children

    @classmethod
    def from_dict(cls, lin: dict) -> "LineageGraph":
        g = cls()
        for n in lin.get("nodes", []) or []:
            if isinstance(n, dict) and n.get("id"):
                g.nodes[str(n["id"])] = n
        for e in lin.get("edges", []) or []:
            if not isinstance(e, dict):
                continue
            a, b = str(e.get("from", "")), str(e.get("to", ""))
            if not a or not b:
                continue
            for x in (a, b):
                g.nodes.setdefault(x, {"id": x, "type": "unknown"})
            g.down.setdefault(a, set()).add(b)
            g.up.setdefault(b, set()).add(a)
        return g

    # --------------------------------------------------------------- lookup
    def resolve(self, name: str | None) -> str | None:
        """Map a free-text component name (from an alert/log) onto a lineage node id."""
        if not name:
            return None
        if name in self.nodes:
            return name
        n = _norm(name)
        if not n:
            return None
        for nid in self.nodes:
            if _norm(nid) == n:
                return nid
        # suffix / containment match, prefer the longest node id
        cands = [nid for nid in self.nodes if _norm(nid).endswith(n) or n.endswith(_norm(nid))
                 or (len(n) > 6 and n in _norm(nid))]
        if cands:
            return max(cands, key=len)
        last = re.split(r"[./:]", name)[-1]
        ln = _norm(last)
        if len(ln) >= 5:
            cands = [nid for nid in self.nodes if _norm(re.split(r"[./:]", nid)[-1]) == ln]
            if len(cands) == 1:
                return cands[0]
        return None

    # ------------------------------------------------------------ traversal
    def _bfs(self, start: str, adj: dict[str, set[str]], depth: int) -> dict[str, int]:
        dist = {start: 0}
        q = deque([start])
        while q:
            cur = q.popleft()
            if dist[cur] >= depth:
                continue
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in dist:
                    dist[nxt] = dist[cur] + 1
                    q.append(nxt)
        return dist

    def upstream(self, node: str, depth: int = 10) -> dict[str, int]:
        return self._bfs(node, self.up, depth) if node in self.nodes else {}

    def downstream(self, node: str, depth: int = 10) -> dict[str, int]:
        return self._bfs(node, self.down, depth) if node in self.nodes else {}

    def path(self, src: str, dst: str) -> list[str]:
        """Shortest directed path src -> ... -> dst (following data flow)."""
        if src not in self.nodes or dst not in self.nodes:
            return []
        prev: dict[str, str | None] = {src: None}
        q = deque([src])
        while q:
            cur = q.popleft()
            if cur == dst:
                break
            for nxt in sorted(self.down.get(cur, ())):
                if nxt not in prev:
                    prev[nxt] = cur
                    q.append(nxt)
        if dst not in prev:
            return []
        out, cur = [], dst
        while cur is not None:
            out.append(cur)
            cur = prev[cur]
        return list(reversed(out))

    def blast_radius(self, node: str) -> dict:
        ds = self.downstream(node)
        ds.pop(node, None)
        tiers = {"tier1": 0, "tier2": 0, "tier3": 0}
        consumers: list[str] = []
        for nid in ds:
            n = self.nodes.get(nid, {})
            t = str(n.get("criticality", "")).lower()
            if t in tiers:
                tiers[t] += 1
            consumers += [str(c) for c in n.get("consumers", []) or []]
        own = self.nodes.get(node, {})
        consumers += [str(c) for c in own.get("consumers", []) or []]
        return {"downstream_nodes": sorted(ds, key=lambda x: (ds[x], x)), "by_tier": tiers,
                "consumers": sorted(set(consumers))}

    def node(self, nid: str) -> dict:
        return self.nodes.get(nid, {"id": nid})

    def sources_of(self, node: str) -> list[str]:
        ups = self.upstream(node)
        return sorted(n for n in ups if not self.up.get(n))
