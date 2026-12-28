"""Put the official Japanese translations into the table fields CN reads.

The CN runtime is hard-wired to LanguageType.SimplifiedChinese. Instead of
modifying executable code, we overlay Japanese text on the fields it already
reads. This keeps CN-only logic and makes untranslated new entries fall back to
their original CN text instead of becoming blank.
"""
import os
import struct

from .protobuf_wire import Field, WireError, parse_fields, serialize, set_string, text


def _entry_id(entry):
    if not entry or entry[0].number != 1:
        return None
    if entry[0].wire == 0:
        return int(entry[0].value)
    if entry[0].wire == 5 and len(entry[0].value) == 4:
        return struct.unpack("<I", entry[0].value)[0]
    return None


def _value(entry, number):
    return next((f for f in entry if f.number == number and f.wire == 2), None)


def _entry_text(entry, number):
    f = _value(entry, number)
    return text(f) if f is not None and f.wire == 2 else ""


def _entries_from(buf):
    out = []
    for f in parse_fields(buf):
        if f.number == 1 and f.wire == 2:
            try:
                e = parse_fields(f.value)
            except WireError:
                continue
            if _entry_id(e) is not None:
                out.append(e)
    return out


def build_str_replacements(cn_assets, int_assets):
    """Build patched STR* table payloads plus maintenance statistics."""
    patched = {}
    stats = []
    samples = []
    for fn in sorted(cn_assets):
        if not (fn.startswith("STR") and fn.endswith(".bin")):
            continue
        if fn not in int_assets:
            stats.append({"table": fn, "entries": 0, "translated": 0, "fallback": 0, "reason": "missing in INT"})
            continue
        cn_raw, int_raw = cn_assets[fn], int_assets[fn]
        top = parse_fields(cn_raw)
        int_by_id = {_entry_id(e): e for e in _entries_from(int_raw)}
        counts = {"entries": 0, "translated": 0, "fallback": 0}

        def overlay_entry(e, count=True):
            eid = _entry_id(e)
            if eid is None:
                return e
            if count:
                counts["entries"] += 1
            cn_s = _entry_text(e, 2)
            ie = int_by_id.get(eid)
            chosen = None
            if ie is not None:
                int_s_f, jp_f = _value(ie, 2), _value(ie, 4)
                if int_s_f is not None and jp_f is not None and int_s_f.wire == 2 and jp_f.wire == 2:
                    int_s = text(int_s_f)
                    jp = text(jp_f)
                    # Only use a translation while its source string still matches.
                    if jp and int_s == cn_s:
                        chosen = jp
                        if count:
                            counts["translated"] += 1
            if chosen is None:
                chosen = cn_s
                if count:
                    counts["fallback"] += 1
                    if len(samples) < 30:
                        samples.append((fn, eid, cn_s[:80]))
            if chosen != cn_s:
                e = set_string(e, 2, chosen)
            return e

        new_top = []
        for f in top:
            if f.number == 1 and f.wire == 2:
                e = parse_fields(f.value)
                if _entry_id(e) is not None:
                    f = Field(1, 2, serialize(overlay_entry(e)))
            elif f.number == 2 and f.wire == 2:
                # Generated protobuf repeats the same localized object inside
                # MapField<int, LocalConfigure>; keep both representations in sync.
                me = parse_fields(f.value)
                for mf in me:
                    if mf.number == 2 and mf.wire == 2:
                        e = parse_fields(mf.value)
                        if _entry_id(e) is not None:
                            mf.value = serialize(overlay_entry(e, count=False))
                f = Field(2, 2, serialize(me))
            new_top.append(f)
        out = serialize(new_top)
        parse_fields(out)
        patched[fn] = out
        stats.append({"table": fn, **counts, "cn_bytes": len(cn_raw), "patched_bytes": len(out)})
    return patched, stats, samples


def patch_font_keys(cn_font_payload):
    """Make the SimplifiedChinese font slot resolve to the existing JP fonts."""
    top = parse_fields(cn_font_payload)
    changed = 0

    def patch(e):
        nonlocal changed
        cn_f, jp_f = _value(e, 3), _value(e, 5)
        if cn_f is not None and jp_f is not None:
            jp = text(jp_f)
            if jp and text(cn_f) != jp:
                changed += 1
                return set_string(e, 3, jp)
        return e

    new_top = []
    for f in top:
        if f.number == 1 and f.wire == 2:
            f = Field(1, 2, serialize(patch(parse_fields(f.value))))
        elif f.number == 2 and f.wire == 2:
            me = parse_fields(f.value)
            for mf in me:
                if mf.number == 2 and mf.wire == 2:
                    mf.value = serialize(patch(parse_fields(mf.value)))
            f = Field(2, 2, serialize(me))
        new_top.append(f)
    return serialize(new_top), changed
