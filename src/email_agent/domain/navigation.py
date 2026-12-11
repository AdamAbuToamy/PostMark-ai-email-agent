"""Bounded navigation structure; never classifies messages or invents labels."""
MAX_DEPTH = 3


def ancestry(category, catalog):
    """Return root-to-node path, or an empty path for cycles/orphans/overdepth."""
    nodes = {n["id"]: n for n in catalog}
    return _ancestry(category, nodes)


def _ancestry(category, nodes):
    path = []
    seen = set()
    while category:
        if category in seen or category not in nodes or len(path) >= MAX_DEPTH:
            return []
        seen.add(category)
        node = nodes[category]
        path.append(node)
        category = node.get("parent_id")
    path.reverse()
    return path if path and path[0].get("kind") == "root" else []


def descendant_index(catalog):
    """Build bounded, validated subtree membership once for the whole catalog."""
    nodes = {n["id"]: n for n in catalog}
    result = {}
    for node in catalog:
        for parent in _ancestry(node["id"], nodes):
            result.setdefault(parent["id"], []).append(node["id"])
    return result


def descendant_ids(category, catalog):
    return descendant_index(catalog).get(category, [])


def section_parent_ids(catalog):
    return {n["id"] for n in catalog
            if (path := ancestry(n["id"], catalog)) and len(path) < MAX_DEPTH}
