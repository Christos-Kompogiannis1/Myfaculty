from django.utils.translation import gettext as _

from . import solver


def _hours(problem, n_slots):
    first = problem["slots"][0]
    value = n_slots * (first["end"] - first["start"]) / 60
    return int(value) if float(value).is_integer() else round(value, 1)


def teacher_problems(problem, staff_id, selected):
    """Ελέγχει αν οι επιλεγμένες ώρες (set από slot ids) αρκούν για τα μαθήματα του διδάσκοντα.
    Επιστρέφει λίστα μηνυμάτων· κενή = εντάξει."""
    run = solver._runs(problem["slots"])
    selected = set(selected)
    messages, needed = [], 0
    for se in problem["sessions"]:
        if staff_id not in se["instructors"]:
            continue
        needed += se["n_slots"]
        allowed = set(se["allowed_slots"])
        fits = False
        for start in allowed:
            cover = run(start, se["n_slots"])
            if cover is not None and all(c in allowed and c in selected for c in cover):
                fits = True
                break
        if not fits:
            messages.append(
                _(
                    "%(session)s: χρειάζονται %(h)s συνεχόμενες ώρες μέσα στο ωράριο του "
                    "προγράμματος και δεν έχεις δηλώσει τέτοιο διάστημα."
                )
                % {"session": se["label"], "h": _hours(problem, se["n_slots"])}
            )
    if needed and len(selected) < needed:
        messages.insert(
            0,
            _(
                "Διδάσκεις %(need)s ώρες την εβδομάδα αλλά έχεις δηλώσει μόνο %(have)s διαθέσιμες."
            )
            % {"need": _hours(problem, needed), "have": _hours(problem, len(selected))},
        )
    return messages


def solve_issues(problem, names):
    """names: {staff_id: όνομα}. Επιστρέφει (διδάσκοντες χωρίς υποβολή, συνεδρίες χωρίς λύση)."""
    sessions = {s["id"]: s for s in problem["sessions"]}
    submitted = set(problem.get("availability", {}))
    teachers = {i for s in problem["sessions"] for i in s["instructors"]}
    missing = sorted(names.get(i, str(i)) for i in teachers - submitted)
    _cands, why = solver.candidates(problem)
    issues = []
    for sid, reason in why.items():
        who = ", ".join(names.get(i, str(i)) for i in sessions[sid]["instructors"])
        text = "%s: %s" % (sessions[sid]["label"], reason)
        issues.append("%s (%s)" % (text, who) if who else text)
    return missing, issues


def solve_preflight(timetable):
    """Για τη σελίδα της γραμματείας, πριν τον solver."""
    from myprofile.models import StaffMember

    from .tasks import build_problem

    problem = build_problem(timetable)
    ids = {i for s in problem["sessions"] for i in s["instructors"]}
    names = {
        s.pk: (s.display_name or str(s)) for s in StaffMember.objects.filter(pk__in=ids)
    }
    missing, issues = solve_issues(problem, names)
    return {"missing": missing, "issues": issues}
