import re
import sys
import yaml


def load_layer(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def keep_verified(layer, allowed=("verified",)):
    """Return a copy holding only entries whose status is in `allowed`."""
    out = {"layer": layer["layer"], "tables": []}
    for t in layer.get("tables", []):
        if t.get("status") not in allowed:
            continue
        t = dict(t)
        t["columns"] = [c for c in t.get("columns", []) if c.get("status") in allowed]
        out["tables"].append(t)
    for section in ("relationships", "metrics", "rules", "vocabulary", "examples"):
        out[section] = [e for e in layer.get(section, []) if e.get("status") in allowed]
    return out


def one_line(x):
    return " ".join(str(x).split())


def flat(x):
    """Turn a list or dict from the YAML into plain readable text."""
    if isinstance(x, list):
        return "; ".join(str(i) for i in x)
    if isinstance(x, dict):
        return "; ".join(f"{k}: {v}" for k, v in x.items())
    return str(x)


def resolve_labels(text, joins):
    """Replace a join label (e.g. line_invoice) with the join SQL it stands for,
    so the model never sees a name it could mistake for a table."""
    for name, join_sql in joins.items():
        text = re.sub(rf"\b{re.escape(name)}\b", lambda m, s=join_sql: f"[{s}]", text)
    return text


def build_context(v):
    """Turn a (filtered) layer into plain text for the model's prompt."""
    info = v["layer"]
    joins = {r["name"]: one_line(r["join"]) for r in v["relationships"]}

    L = [f"DATABASE: {info['database']} (dialect: {info['dialect']}). "
         f"Data period: {info['data_period']}.", "", "TABLES"]
    for t in v["tables"]:
        L.append(f"- {t['name']}: {one_line(t.get('description', 'unknown')).rstrip('.')}. "
                 f"Grain: {one_line(t.get('grain', 'unknown')).rstrip('.')}.")
        for c in t["columns"]:
            parts = [f"{c['name']} {c.get('type', 'unknown')}: "
                     f"{one_line(c.get('description', 'unknown')).rstrip('.')}"]
            for key in ("unit", "format", "convert", "nulls_mean", "note", "warning", "references"):
                if key in c:
                    parts.append(f"{key}={one_line(c[key])}")
            if "values" in c:
                parts.append("values=" + ", ".join(f"{k} ({d})" for k, d in c["values"].items()))
            if c.get("pii"):
                parts.append("PERSONAL DATA")
            L.append("    " + "; ".join(parts))

    L += ["", "JOINS (no foreign keys exist; use only these joins, copied exactly)"]
    for r in v["relationships"]:
        text = f"- ({r['cardinality']}) {joins[r['name']]}"
        if "warning" in r:
            text += f" WARNING: {one_line(r['warning'])}"
        L.append(text)

    L += ["", "METRICS"]
    for m in v["metrics"]:
        L.append(f"- {m['name']}: {m['description']} Expression: {m['expression']}; "
                 f"base table: {m['base_table']}; time column: {m.get('time_column', 'none')}")
        for key in ("required_joins", "dimensions", "note"):
            if key in m:
                L.append(f"    {key}: {resolve_labels(one_line(flat(m[key])), joins)}")

    L += ["", "RULES"]
    L += [f"- {one_line(r['rule'])}" for r in v["rules"]]

    L += ["", "VOCABULARY"]
    for t in v["vocabulary"]:
        meaning = resolve_labels(t["maps_to"], joins).replace("relationship ", "the join ")
        L.append(f"- \"{t['term']}\" (also: {', '.join(t.get('also', []))}) means {meaning}")

    L += ["", "EXAMPLES"]
    for e in v["examples"]:
        L += [f"Q: {e['question']}", f"SQL: {one_line(e['sql'])}"]
    return "\n".join(L)


def summarize(layer, v):
    info = layer["layer"]
    print(f"Layer {info['name']}: database={info['database']}, dialect={info['dialect']}")
    n_cols = sum(len(t.get("columns", [])) for t in layer["tables"])
    k_cols = sum(len(t["columns"]) for t in v["tables"])
    print(f"  tables         {len(v['tables'])} kept of {len(layer['tables'])}")
    print(f"  columns        {k_cols} kept of {n_cols}")
    for s in ("relationships", "metrics", "rules", "vocabulary", "examples"):
        print(f"  {s:<14} {len(v[s])} kept of {len(layer.get(s, []))}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = args[0] if args else "semantic/semantic_layer_postgres.yaml"
    dev = "--include-draft" in sys.argv
    allowed = ("verified", "draft") if dev else ("verified",)
    if dev:
        print("WARNING: draft entries included. Development only, not reviewed.\n")
    layer = load_layer(path)
    v = keep_verified(layer, allowed)
    summarize(layer, v)
    if "--print" in sys.argv:
        print("\n" + build_context(v))