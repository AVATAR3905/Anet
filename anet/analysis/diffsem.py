"""Change semantics: read a diff (and its summary) and say *what kind* of change it is.

A bag-of-words overlap between a change and the errors cannot tell "worker max 12 -> 3" from
"worker max 3 -> 4", or a retyped field from a new optional one. This module classifies a change
into generic mechanisms that playbooks can weight (feature names ``change_mech_<mechanism>``):

  capacity_decrease      a sizing/concurrency/memory/quota-like value went down, or a machine type shrank
  capacity_increase      the same kind of value went up (e.g. more parallel requests -> rate limits)
  timeout_decrease       a timeout/deadline/TTL-like value went down
  type_change            a field's declared type changed, or its value changed kind (number -> text)
  field_removed          a field/column/key disappeared (or was renamed) in a schema-like change
  join_change            join/key/grouping logic changed in SQL
  filter_change          a WHERE/filter condition changed in SQL
  dependency_major_bump  a pinned dependency moved to a new major version
  dependency_bump        any other dependency version move
  credential_rotation    a secret/key/certificate was rotated, revoked, re-versioned or replaced
  permission_removed     a role/member/permission binding was removed (not replaced)
  permission_added       only grants were added (cannot cause a permission denial)
  network_change         firewall/ingress/egress/CIDR/DNS/TLS/endpoint settings changed
  endpoint_change        a URL/host/API version/project/dataset/bucket reference changed
  additive_only          the diff only adds lines (new optional column, docs, new flag)

Everything here is generic text analysis of the diff the agent retrieved. Nothing refers to a
particular incident, and each finding keeps the diff line it came from, so it can be cited.
"""
from __future__ import annotations

import re

_KV = re.compile(r"""^\s*["']?([A-Za-z_][\w.\-:\[\]"']*?)["']?\s*(?:=|:|==|>=|~=)\s*(.+?)\s*,?\s*$""")
_NUM = re.compile(r"^-?\d+(?:\.\d+)?\s*(k|m|g|gb|mb|gi|mi|ki|kb|%|s|ms|m|h|d)?$", re.I)
_UNIT = {"k": 1e3, "kb": 1e3, "ki": 1024, "m": 1e6, "mb": 1e6, "mi": 1024 ** 2, "g": 1e9, "gb": 1e9, "gi": 1024 ** 3,
         "ms": 1e-3, "s": 1, "h": 3600, "d": 86400, "%": 1}

CAPACITY_KEY = re.compile(r"(worker|instance|node|replica|count|max|min_|pool|slot|concurren|parallel|thread|"
                          r"memory|mem\b|_mem|ram|cpu|core|heap|quota|limit|capacity|executor|partitions?\b|shards?|"
                          r"batch_?size|buffer|disk|storage_gb|rps|qps|rate|throughput|connections?)", re.I)
TIMEOUT_KEY = re.compile(r"(timeout|deadline|ack_?deadline|grace)", re.I)
RETENTION_KEY = re.compile(r"(expir|\bttl\b|_ttl|ttl_|retention|time_?to_?live|lifecycle|delete_?after|max_?age|keep_?days)", re.I)
INVERSE_RATE_KEY = re.compile(r"(page_?size|per_?page|fetch_?size|chunk_?size|records_?per_?(call|request))", re.I)
VOLUME_KEY = re.compile(r"(lookback|look_back|window_?(hours|days|minutes)|history_?(days|hours)|backfill_?days)", re.I)
SCHEDULE_KEY = re.compile(r"(schedule|cron|interval|frequency|cadence|every|rate)", re.I)
RATE_KEY = re.compile(r"(concurren|parallel|rps|qps|rate|requests?_per|batch_?size|threads?|workers?)", re.I)
TYPE_WORDS = {"int", "integer", "int64", "int32", "bigint", "long", "float", "float64", "double", "numeric", "decimal",
              "number", "string", "str", "text", "varchar", "bool", "boolean", "timestamp", "date", "datetime", "bytes",
              "record", "struct", "array", "json"}
SECRET_KEY = re.compile(r"(secret|password|passwd|credential|api_?key|client_?secret|private_?key|token|certificate|cert\b|"
                        r"\bkey_?version|versions/\d+|keyring|kms)", re.I)
ROTATE_WORDS = re.compile(r"\b(rotat\w*|revok\w*|re-?issu\w*|regenerat\w*|disable[sd]?\s+(the\s+)?(previous|old)|"
                          r"destroy\w*\s+(old|previous)|new (key|secret|cert)|renew\w*)\b", re.I)
ROLE_LINE = re.compile(r"(\broles?/|\brole\b\s*[:=]|\bmember\b\s*[:=]|\bmembers\b|grant|permission|binding|\bacl\b|"
                       r"policy|scopes?\b)", re.I)
NET_KEY = re.compile(r"(firewall|ingress|egress|cidr|source_ranges|allow(ed)?_?ips?|vpc|subnet|dns|tls|ssl|"
                     r"\bport\b|proxy|private_?endpoint|peering|nat\b)", re.I)
ENDPOINT_KEY = re.compile(r"(url|uri|host|endpoint|base_?path|api_?version|project|dataset|bucket|topic|subscription|"
                          r"table|schema|region|location|path)", re.I)
SQL_JOIN = re.compile(r"\b(join|using\s*\(|\bon\b\s+\w|group\s+by|partition\s+by|qualify|distinct|union)\b", re.I)
SQL_FILTER = re.compile(r"\b(where|having|filter\s*\(|and\s+\w+\s*(=|<|>|in\b|is\b)|or\s+\w+\s*(=|<|>))", re.I)
DEP_LINE = re.compile(r"^\s*([A-Za-z0-9_.\-\[\]]+)\s*(==|>=|~=|=|:|@|\s)\s*\"?\^?~?v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", re.I)
DEP_FILE = re.compile(r"(requirements.*\.txt|pyproject\.toml|poetry\.lock|package(-lock)?\.json|pom\.xml|build\.gradle|"
                      r"go\.(mod|sum)|Cargo\.toml|Gemfile|setup\.(py|cfg)|Pipfile|\.lock$|environment\.ya?ml)", re.I)
SCHEMA_FILE = re.compile(r"(\.avsc|\.proto|schema|contract|\.sql$|/models?/|dto|event|serializ)", re.I)
FORMAT_CALL = re.compile(r"(format|display|humani[sz]e|to_?string|str\(|repr\(|f[\"']|\.join\(|stringify|serialize)", re.I)
MACHINE = re.compile(r"\b([a-z]\d[a-z]?)-(standard|highmem|highcpu|megamem|ultramem|custom)-(\d+)\b", re.I)
_MACHINE_RANK = {"highcpu": 1, "standard": 2, "highmem": 3, "megamem": 4, "ultramem": 5, "custom": 2}


def _split(diff: str) -> tuple[list[str], list[str]]:
    rem, add = [], []
    for line in str(diff or "").splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("-"):
            rem.append(line[1:])
        elif line.startswith("+"):
            add.append(line[1:])
    return rem, add


def _num(v: str) -> float | None:
    v = v.strip().strip("\"'").strip()
    m = _NUM.match(v)
    if not m:
        return None
    try:
        base = float(re.match(r"-?\d+(?:\.\d+)?", v).group(0))
    except (AttributeError, ValueError):
        return None
    return base * _UNIT.get((m.group(1) or "").lower(), 1)


def _kv(lines: list[str]) -> dict[str, tuple[str, str]]:
    out = {}
    for l in lines:
        m = _KV.match(l)
        if m:
            k = m.group(1).strip("\"'").lower()
            out[k] = (m.group(2).strip(), l.strip())
    return out


def runs_per_day(v: str) -> float | None:
    """Approximate executions per day of a schedule value: cron (5 fields), @hourly-style, 'rate(5 minutes)',
    'every 10m', or a bare interval in minutes. None when it cannot be read."""
    s = v.strip().strip("\"'").strip().lower()
    named = {"@yearly": 1 / 365, "@annually": 1 / 365, "@monthly": 1 / 30, "@weekly": 1 / 7, "@daily": 1, "@midnight": 1,
             "@hourly": 24}
    if s in named:
        return named[s]
    m = re.match(r"(?:rate\(|every\s*)?(\d+)\s*(s|sec|seconds?|m|min|minutes?|h|hours?|d|days?)\)?$", s)
    if m:
        n, u = float(m.group(1)), m.group(2)[0]
        per = {"s": 86400, "m": 1440, "h": 24, "d": 1}[u]
        return per / n if n else None
    f = s.split()
    if len(f) in (5, 6):
        def count(field: str, span: int) -> float:
            if field in ("*", "?"):
                return span
            if field.startswith("*/") and field[2:].isdigit():
                return span / int(field[2:])
            total = 0.0
            for part in field.split(","):
                if "/" in part:
                    rng, step = part.split("/", 1)
                    lo, _, hi = rng.partition("-")
                    if lo.isdigit() and hi.isdigit() and step.isdigit():
                        total += (int(hi) - int(lo)) / int(step) + 1
                    else:
                        total += 1
                elif "-" in part:
                    lo, hi = part.split("-", 1)
                    total += (int(hi) - int(lo) + 1) if lo.isdigit() and hi.isdigit() else 1
                else:
                    total += 1
            return total
        mins, hours = f[0], f[1]
        return count(mins, 60) * count(hours, 24)
    return None


def _kind(v: str) -> str:
    v = v.strip().rstrip(",").strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", v):
        return "number"
    if v.lower() in ("true", "false"):
        return "bool"
    if v.lower() in ("null", "none", "nil"):
        return "null"
    if v.startswith(("\"", "'")):
        return "text"
    return "other"


def _declared_type(v: str) -> str | None:
    t = re.sub(r"[^a-z0-9]", "", v.lower())
    return t if t in {re.sub(r"[^a-z0-9]", "", x) for x in TYPE_WORDS} else None


def analyse_change(change: dict) -> list[dict]:
    """Mechanisms found in one change record: [{"mechanism", "detail", "line"}]."""
    diff = str(change.get("diff") or "")
    summary = str(change.get("summary") or "")
    files = [str(f) for f in change.get("files", []) or []]
    ctype = str(change.get("type") or "").lower()
    rem, add = _split(diff)
    found: dict[str, dict] = {}

    def hit(mech: str, detail: str, line: str = ""):
        found.setdefault(mech, {"mechanism": mech, "detail": detail[:200], "line": line[:240]})

    krem, kadd = _kv(rem), _kv(add)
    for k in sorted(set(krem) & set(kadd)):
        (ov, oline), (nv, nline) = krem[k], kadd[k]
        if ov == nv:
            continue
        if SCHEDULE_KEY.search(k):
            ro, rn = runs_per_day(ov), runs_per_day(nv)
            if ro and rn and rn > ro * 1.5:
                hit("rate_increase", f"{k}: runs/day {ro:g} -> {rn:g}", nline)
                continue
            if ro and rn and rn < ro / 1.5:
                hit("frequency_decrease", f"{k}: runs/day {ro:g} -> {rn:g}", nline)
                continue
        a, b = _num(ov), _num(nv)
        if a is not None and b is not None and a != b:
            if RETENTION_KEY.search(k):
                if b < a:
                    hit("retention_reduced", f"{k}: {ov} -> {nv}", nline)
            elif INVERSE_RATE_KEY.search(k):
                if b < a:
                    hit("rate_increase", f"{k}: {ov} -> {nv} (more requests for the same data)", nline)
            elif VOLUME_KEY.search(k):
                if b > a:
                    hit("rate_increase", f"{k}: {ov} -> {nv} (more data per run)", nline)
            elif TIMEOUT_KEY.search(k):
                if b < a:
                    hit("timeout_decrease", f"{k}: {ov} -> {nv}", nline)
            elif CAPACITY_KEY.search(k):
                hit("capacity_decrease" if b < a else "capacity_increase", f"{k}: {ov} -> {nv}", nline)
                if b > a and RATE_KEY.search(k):
                    hit("rate_increase", f"{k}: {ov} -> {nv}", nline)
            continue
        # declared type change ("type": "integer" -> "type": "string") or value kind change (1299 -> "1299 EUR")
        dt_o, dt_n = _declared_type(ov), _declared_type(nv)
        if dt_o and dt_n and dt_o != dt_n:
            hit("type_change", f"{k}: {ov} -> {nv}", nline)
            continue
        # a plain value is now passed through a formatter: the field becomes display text
        if re.fullmatch(r"[\w.\[\]\"']+", ov.rstrip(",")) and FORMAT_CALL.search(nv) and not FORMAT_CALL.search(ov):
            hit("type_change", f"{k}: value now formatted ({ov} -> {nv})", nline)
            continue
        ko, kn = _kind(ov), _kind(nv)
        if ko != kn and {ko, kn} <= {"number", "text", "bool", "null"} and "null" not in (ko, kn):
            hit("type_change", f"{k}: value kind {ko} -> {kn} ({ov} -> {nv})", nline)
            continue
        if SECRET_KEY.search(k) or SECRET_KEY.search(ov + nv):
            hit("credential_rotation", f"{k} changed", nline)
            continue
        if NET_KEY.search(k):
            hit("network_change", f"{k}: {ov} -> {nv}", nline)
            continue
        if ENDPOINT_KEY.search(k):
            hit("endpoint_change", f"{k}: {ov} -> {nv}", nline)

    # an expiry/TTL/retention setting that appears where there was none: old data starts being deleted
    for k, (nv, nline) in sorted(kadd.items()):
        if k not in krem and RETENTION_KEY.search(k) and not re.search(r"\b(null|none|0|false|never)\b", nv, re.I):
            hit("retention_reduced", f"{k} added ({nv[:60]})", nline)
            break

    # machine type shrink (n2-highmem-8 -> n2-standard-4)
    mo = [m for l in rem for m in MACHINE.finditer(l)]
    mn = [m for l in add for m in MACHINE.finditer(l)]
    if mo and mn:
        o, n = mo[0], mn[0]
        if (int(n.group(3)) < int(o.group(3))) or (_MACHINE_RANK.get(n.group(2).lower(), 2) <
                                                   _MACHINE_RANK.get(o.group(2).lower(), 2)):
            hit("capacity_decrease", f"machine type {o.group(0)} -> {n.group(0)}",
                next((l for l in add if n.group(0) in l), ""))

    # dependencies
    if ctype == "dependency" or any(DEP_FILE.search(f) for f in files) or re.search(r"\bbump|upgrade|renovate|dependabot", summary, re.I):
        def deps(lines):
            d = {}
            for l in lines:
                m = DEP_LINE.match(l)
                if m and not ROLE_LINE.search(l):
                    d[m.group(1).lower()] = (int(m.group(3)), l.strip())
            return d
        do, dn = deps(rem), deps(add)
        for p in sorted(set(do) & set(dn)):
            if dn[p][0] > do[p][0]:
                hit("dependency_major_bump", f"{p} major {do[p][0]} -> {dn[p][0]}", dn[p][1])
            elif dn[p][1] != do[p][1]:
                hit("dependency_bump", f"{p} version change", dn[p][1])
        if not (set(do) & set(dn)):
            m = re.search(r"([A-Za-z0-9_.\-]+)\s+(?:from\s+)?v?(\d+)[\w.\-]*\s*(?:->|→|to)\s*v?(\d+)", summary)
            if m:
                hit("dependency_major_bump" if int(m.group(3)) > int(m.group(2)) else "dependency_bump",
                    f"{m.group(1)} {m.group(2)} -> {m.group(3)} (from summary)", summary)

    # credentials: rotation words in summary/diff, or secret-ish lines changed
    blob = summary + "\n" + diff
    if ROTATE_WORDS.search(blob) and (SECRET_KEY.search(blob) or ctype in ("config", "infra", "iam")):
        line = next((l for l in add + rem if ROTATE_WORDS.search(l) or SECRET_KEY.search(l)), summary)
        hit("credential_rotation", "secret/key/certificate rotated or revoked", line)

    # permissions
    role_rem = [l for l in rem if ROLE_LINE.search(l)]
    role_add = [l for l in add if ROLE_LINE.search(l)]
    if role_rem:
        kept = {re.sub(r"\s+", "", l) for l in role_add}
        gone = [l for l in role_rem if re.sub(r"\s+", "", l) not in kept]
        if gone:
            hit("permission_removed", "binding/role removed", gone[0])
    elif role_add and ctype in ("iam", "infra", "config", "commit"):
        hit("permission_added", "grant only", role_add[0])
    if re.search(r"\b(remove|revoke|drop|delete|downgrade|restrict)\w*\b.{0,40}\b(role|permission|access|grant|binding|member|scope)",
                 summary, re.I):
        hit("permission_removed", "summary says access was removed/restricted", summary)

    # SQL logic
    sql = any(f.lower().endswith(".sql") for f in files) or re.search(r"\bselect\b.+\bfrom\b", diff, re.I | re.S)
    if sql:
        jr = [l for l in rem if SQL_JOIN.search(l)]
        ja = [l for l in add if SQL_JOIN.search(l)]
        if (jr or ja) and {re.sub(r"\s+", " ", l.strip().lower()) for l in jr} != {re.sub(r"\s+", " ", l.strip().lower()) for l in ja}:
            hit("join_change", "join/key/grouping logic changed", (ja or jr)[0])
        fr = [l for l in rem if SQL_FILTER.search(l)]
        fa = [l for l in add if SQL_FILTER.search(l)]
        if (fr or fa) and {l.strip().lower() for l in fr} != {l.strip().lower() for l in fa}:
            hit("filter_change", "filter condition changed", (fa or fr)[0])

    # schema-like removals / renames
    if any(SCHEMA_FILE.search(f) for f in files) or ctype == "schema":
        names_o = set(krem) | {m.group(1).lower() for l in rem for m in re.finditer(r"name\s*[:=]\s*[\"']?(\w+)", l)}
        names_n = set(kadd) | {m.group(1).lower() for l in add for m in re.finditer(r"name\s*[:=]\s*[\"']?(\w+)", l)}
        gone = sorted(n for n in names_o - names_n if len(n) > 2 and not CAPACITY_KEY.search(n))
        if gone and rem and not ROLE_LINE.search(" ".join(rem)):
            hit("field_removed", f"field(s) removed or renamed: {', '.join(gone[:4])}",
                next((l for l in rem if gone[0] in l.lower()), rem[0]))

    # network words in diff lines that changed
    if not any(m in found for m in ("network_change",)) and any(NET_KEY.search(l) for l in rem + add) and rem:
        hit("network_change", "network/TLS setting changed", next(l for l in rem + add if NET_KEY.search(l)))

    if add and not rem and not found:
        hit("additive_only", "only additions", add[0])
    return list(found.values())


def mechanisms(change: dict) -> set[str]:
    return {m["mechanism"] for m in analyse_change(change)}
