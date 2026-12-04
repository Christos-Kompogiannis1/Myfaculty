"""CP-SAT solver for the timetabling problem (pure Python; only gettext is used from Django).

problem = {
  "slots":    [{"id", "day", "start", "end"}],            # start/end in minutes
  "rooms":    [{"id", "name", "capacity", "is_lab"}],
  "sessions": [{"id", "label", "n_slots", "need", "is_lab",
                "instructors": [staff_id], "allowed_slots": [slot_id],
                "locked": {"room", "slot"} | None}],
  "availability": {staff_id: {slot_id: preferred_bool}},   # only teachers who submitted
  "conflict_groups": [[session_id, ...]],                  # no two may overlap in time
}
"""

from django.utils.translation import gettext as _
from ortools.sat.python import cp_model

W_PREF = 3  # reward per preferred slot used by a teacher
W_BLOCK = 2  # penalty per separate teaching block of a teacher in a day
W_SANDWICH = 10  # penalty per lab slot that has theory of the same cohort before and after it, same day
W_GAP = 2  # penalty per idle slot between the first and last class of a student group in a day
W_ORDER = 5  # penalty per pair of consecutive lab groups of a course placed out of order (group k after k+1)


def _successors(slots):
    """slot id -> next slot id if same day and contiguous in time."""
    by_day = {}
    for s in slots:
        by_day.setdefault(s["day"], []).append(s)
    nxt = {}
    for lst in by_day.values():
        lst.sort(key=lambda s: s["start"])
        for a, b in zip(lst, lst[1:]):
            if a["end"] == b["start"]:
                nxt[a["id"]] = b["id"]
    return nxt, by_day


def _runs(slots):
    nxt, _by_day = _successors(slots)

    def run(start, n):
        out = [start]
        while len(out) < n:
            n_ = nxt.get(out[-1])
            if n_ is None:
                return None
            out.append(n_)
        return out

    return run


def _before_after(m, ids, flag, tag):
    """For consecutive slot ids of one day: bef[c] / aft[c] are forced to 1 when some slot strictly
    before / after c has flag[slot] == 1. They are only lower-bounded, which is enough because the
    objective penalises them (the solver keeps them at the true OR)."""
    bef, aft = {}, {}
    for order, store, name in ((ids, bef, "bf"), (ids[::-1], aft, "af")):
        last = None
        for c in order:
            cur = m.NewBoolVar("%s_%s_%s" % (name, tag, c))
            if last is not None:
                m.Add(cur >= store[last])
                if last in flag:
                    m.Add(cur >= flag[last])
            store[c] = cur
            last = c
    return bef, aft


def candidates(problem):
    """Per session: list of (room_id, start_slot_id, covered_slot_ids) that satisfy hard rules."""
    run = _runs(problem["slots"])
    avail = problem.get("availability", {})
    cands, why = {}, {}
    for se in problem["sessions"]:
        allowed = set(se["allowed_slots"])
        rooms = [
            r
            for r in problem["rooms"]
            if r["capacity"] >= se["need"] and bool(r["is_lab"]) == bool(se["is_lab"])
        ]
        if not rooms:
            why[se["id"]] = _(
                "δεν υπάρχει αίθουσα κατάλληλου τύπου/χωρητικότητας (%(need)s θέσεις)"
            ) % {"need": se["need"]}
            cands[se["id"]] = []
            continue
        out = []
        for st in allowed:
            cov = run(st, se["n_slots"])
            if cov is None or any(c not in allowed for c in cov):
                continue
            if any(
                t in avail and not all(c in avail[t] for c in cov)
                for t in se["instructors"]
            ):
                continue
            for r in rooms:
                out.append((r["id"], st, cov))
        cands[se["id"]] = out
        if not out:
            why[se["id"]] = _(
                "δεν υπάρχει χρονικό διάστημα που να χωράει τη διάλεξη/το εργαστήριο "
                "(ώρες προγράμματος/διαθεσιμότητα διδασκόντων)"
            )
    return cands, why


def solve(problem, time_limit=30, workers=8):
    sessions = {s["id"]: s for s in problem["sessions"]}
    cands, why = candidates(problem)
    res = {
        "status": "",
        "objective": None,
        "placements": {},
        "messages": [],
        "invalid_locked": [],
    }

    for sid, reason in why.items():
        res["messages"].append("%s: %s" % (sessions[sid]["label"], reason))
    if why:
        res["status"] = "INFEASIBLE"
        return res

    m = cp_model.CpModel()
    x = {}
    for sid, lst in cands.items():
        for r, st, cov in lst:
            x[sid, r, st] = m.NewBoolVar("x_%s_%s_%s" % (sid, r, st))
        m.AddExactlyOne([x[sid, r, st] for (r, st, _cov) in lst])

    # locked placements
    for se in problem["sessions"]:
        lk = se.get("locked")
        if not lk:
            continue
        key = (se["id"], lk["room"], lk["slot"])
        if key in x:
            m.Add(x[key] == 1)
        else:
            res["invalid_locked"].append(se["id"])

    by_room, by_teacher, by_session = {}, {}, {}
    for (sid, r, st), var in x.items():
        cov = next(c for (rr, s0, c) in cands[sid] if rr == r and s0 == st)
        by_session.setdefault(sid, []).extend([(c, var) for c in cov])
        for c in cov:
            by_room.setdefault((r, c), []).append(var)
            for t in sessions[sid]["instructors"]:
                by_teacher.setdefault((t, c), []).append(var)

    for vs in by_room.values():
        if len(vs) > 1:
            m.AddAtMostOne(vs)
    for vs in by_teacher.values():
        if len(vs) > 1:
            m.AddAtMostOne(vs)

    # conflict groups (same-semester mandatory courses etc.)
    for grp in problem.get("conflict_groups", []):
        per_slot = {}
        for sid in grp:
            for c, var in by_session.get(sid, []):
                per_slot.setdefault(c, []).append(var)
        for vs in per_slot.values():
            if len(vs) > 1:
                m.AddAtMostOne(vs)

    # objective: preferences + fewer teaching blocks
    obj = []
    nxt, _by_day = _successors(problem["slots"])
    prev = {b: a for a, b in nxt.items()}
    avail = problem.get("availability", {})
    teachers = {t for s in problem["sessions"] for t in s["instructors"]}
    for t in teachers:
        busy = {}
        for sl in problem["slots"]:
            vs = by_teacher.get((t, sl["id"]))
            if not vs:
                continue
            b = m.NewBoolVar("b_%s_%s" % (t, sl["id"]))
            m.Add(sum(vs) == b)
            busy[sl["id"]] = b
            if avail.get(t, {}).get(sl["id"]):
                obj.append(W_PREF * b)
        for slot_id, b in busy.items():
            p = prev.get(slot_id)
            st = m.NewBoolVar("st_%s_%s" % (t, slot_id))
            if p in busy:
                m.Add(st >= b - busy[p])
            else:
                m.Add(st >= b)
            obj.append(-W_BLOCK * st)

    # soft: lab not between theory lectures of the same cohort, and no idle slots inside a student group's day
    sand_vars, gap_vars = [], []
    for gi, grp in enumerate(problem.get("conflict_groups", [])):
        th, lb = {}, {}
        for sid in grp:
            target = lb if sessions[sid]["is_lab"] else th
            for c, var in by_session.get(sid, []):
                target.setdefault(c, []).append(var)
        for di, day_slots in enumerate(_by_day.values()):
            ids = [sl["id"] for sl in day_slots]
            tag = "%d_%d" % (gi, di)
            busy = {}
            for c in ids:
                vs = th.get(c, []) + lb.get(c, [])
                if vs:
                    b = m.NewBoolVar("bz_%s_%s" % (tag, c))
                    m.Add(sum(vs) == b)
                    busy[c] = b
            if not busy:
                continue
            bef, aft = _before_after(m, ids, busy, "g" + tag)
            for c in ids:  # idle slot with classes before and after it
                gap = m.NewBoolVar("gp_%s_%s" % (tag, c))
                if c in busy:
                    m.Add(gap >= bef[c] + aft[c] - 1 - busy[c])
                else:
                    m.Add(gap >= bef[c] + aft[c] - 1)
                obj.append(-W_GAP * gap)
                gap_vars.append(gap)
            if th and lb and any(c in lb for c in ids):
                tvar = {}
                for c in ids:
                    if c in th:
                        tvar[c] = m.NewBoolVar("tz_%s_%s" % (tag, c))
                        m.Add(sum(th[c]) == tvar[c])
                if tvar:
                    tb, ta = _before_after(m, ids, tvar, "t" + tag)
                    for c in ids:
                        if c in lb:
                            sand = m.NewBoolVar("sw_%s_%s" % (tag, c))
                            m.Add(sand >= sum(lb[c]) + tb[c] + ta[c] - 2)
                            obj.append(-W_SANDWICH * sand)
                            sand_vars.append(sand)

    n_aux = 0
    ord_vars = []
    # soft: lab group k of a course is held before group k+1 (by day, then time)
    rank = {
        sl["id"]: i
        for i, sl in enumerate(
            sorted(problem["slots"], key=lambda z: (z["day"], z["start"]))
        )
    }
    pos_terms = {}
    for (sid, r, st), var in x.items():
        pos_terms.setdefault(sid, []).append(rank[st] * var)
    by_course = {}
    for se in problem["sessions"]:
        if se["is_lab"] and se.get("course") is not None:
            by_course.setdefault(se["course"], []).append(se)
    for lst in by_course.values():
        lst.sort(key=lambda z: z.get("group") or 0)
        for a, b in zip(lst, lst[1:]):
            n_aux += 1
            viol = m.NewBoolVar("ord_%d" % n_aux)
            m.Add(sum(pos_terms[a["id"]]) - sum(pos_terms[b["id"]]) <= len(rank) * viol)
            obj.append(-W_ORDER * viol)
            ord_vars.append(viol)

    if obj:
        m.Maximize(sum(obj))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = workers
    status = solver.Solve(m)
    res["status"] = solver.StatusName(status)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        res["objective"] = solver.ObjectiveValue() if obj else 0
        for (sid, r, st), var in x.items():
            if solver.Value(var):
                res["placements"][sid] = {"room": r, "slot": st}
        res["bound"] = solver.BestObjectiveBound() if obj else 0
        res["messages"].append(
            _(
                "Εργαστηριακά slots ανάμεσα σε θεωρία: %(sandwich)s, ομάδες εργαστηρίου εκτός σειράς: %(order)s, "
                "κενές ώρες φοιτητών: %(gaps)s, "
                "στόχος %(obj)s (άνω όριο %(bound)s)."
            )
            % {
                "sandwich": sum(solver.Value(v) for v in sand_vars),
                "order": sum(solver.Value(v) for v in ord_vars),
                "gaps": sum(solver.Value(v) for v in gap_vars),
                "obj": "%g" % res["objective"],
                "bound": "%g" % res["bound"],
            }
        )
    elif status == cp_model.INFEASIBLE:
        res["messages"].append(
            _(
                "Δεν υπάρχει εφικτή λύση: οι περιορισμοί (αίθουσες, διαθεσιμότητα, "
                "κλειδωμένα, ίδιο εξάμηνο) συγκρούονται."
            )
        )
    else:
        res["messages"].append(_("Δεν βρέθηκε λύση μέσα στο χρονικό όριο."))
    return res


def check_placements(problem, placements):
    """Independent verifier. Returns list of violation strings."""
    run = _runs(problem["slots"])
    sessions = {s["id"]: s for s in problem["sessions"]}
    rooms = {r["id"]: r for r in problem["rooms"]}
    avail = problem.get("availability", {})
    bad, room_use, teach_use, cov_of = [], {}, {}, {}
    for sid, p in placements.items():
        se, r = sessions[sid], rooms[p["room"]]
        cov = run(p["slot"], se["n_slots"])
        if cov is None:
            bad.append(_("%(label)s: μη συνεχόμενα slots") % {"label": se["label"]})
            continue
        cov_of[sid] = cov
        if r["capacity"] < se["need"]:
            bad.append(_("%(label)s: χωρητικότητα") % {"label": se["label"]})
        if bool(r["is_lab"]) != bool(se["is_lab"]):
            bad.append(_("%(label)s: τύπος αίθουσας") % {"label": se["label"]})
        for c in cov:
            if c not in se["allowed_slots"]:
                bad.append(_("%(label)s: εκτός ωραρίου") % {"label": se["label"]})
            if (p["room"], c) in room_use:
                bad.append(
                    _("%(label)s: σύγκρουση αίθουσας με %(other)s")
                    % {"label": se["label"], "other": room_use[p["room"], c]}
                )
            room_use[p["room"], c] = se["label"]
            for t in se["instructors"]:
                if t in avail and c not in avail[t]:
                    bad.append(
                        _("%(label)s: μη διαθέσιμος διδάσκων") % {"label": se["label"]}
                    )
                if (t, c) in teach_use:
                    bad.append(
                        _("%(label)s: σύγκρουση διδάσκοντα με %(other)s")
                        % {"label": se["label"], "other": teach_use[t, c]}
                    )
                teach_use[t, c] = se["label"]
    for grp in problem.get("conflict_groups", []):
        seen = {}
        for sid in grp:
            for c in cov_of.get(sid, []):
                if c in seen:
                    bad.append(
                        _("%(label)s: σύγκρουση εξαμήνου με %(other)s")
                        % {
                            "label": sessions[sid]["label"],
                            "other": sessions[seen[c]]["label"],
                        }
                    )
                seen[c] = sid
    return bad
