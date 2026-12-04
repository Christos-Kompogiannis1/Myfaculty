import math
from collections import defaultdict

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import override

from . import solver
from .models import (
    CourseSession,
    ProgramTimeWindow,
    Room,
    SlotAvailability,
    TeacherSubmission,
    Timetable,
    TimetableEntry,
)


def minutes(t):
    return t.hour * 60 + t.minute


def build_problem(timetable):
    """Μετατρέπει τα δεδομένα της βάσης στο λεξικό που καταλαβαίνει ο solver."""
    slots = list(timetable.slots.filter(blocked=False))
    slot_ids = {s.pk for s in slots}
    rooms = [
        {"id": r.pk, "name": r.name, "capacity": r.capacity, "is_lab": r.is_lab}
        for r in Room.objects.filter(department=timetable.department, active=True)
    ]
    cohorts = {(c.program_id, c.semester): c.students for c in timetable.cohorts.all()}
    missing = []
    entries = {e.session_id: e for e in timetable.entries.filter(locked=True)}
    allowed_cache = {}
    sessions, groups = [], defaultdict(list)
    queryset = timetable.sessions.select_related(
        "course", "course__program"
    ).prefetch_related("instructors", "course__lab_courses")
    for s in queryset:
        course = s.course
        program_id = course.program_id
        if program_id not in allowed_cache:
            allowed_cache[program_id] = list(
                ProgramTimeWindow.allowed_slots(timetable, course.program).values_list(
                    "pk", flat=True
                )
            )
        students = cohorts.get((program_id, int(course.semester)))
        if students is None:
            label = f"{course.program} {_('εξ.')} {int(course.semester)}"
            if label not in missing:
                missing.append(label)
            students = 0
        is_lab = s.kind == CourseSession.LAB
        need = (
            math.ceil(students / max(len(course.lab_courses.all()), 1))
            if is_lab
            else students
        )
        entry = entries.get(s.pk)
        sessions.append(
            {
                "id": s.pk,
                "label": str(s),
                "n_slots": s.n_slots,
                "need": need,
                "is_lab": is_lab,
                "instructors": [i.pk for i in s.instructors.all()],
                "allowed_slots": [
                    i for i in allowed_cache[program_id] if i in slot_ids
                ],
                "course": course.pk,
                "group": s.group_no,
                "locked": {"room": entry.room_id, "slot": entry.slot_id}
                if entry
                else None,
            }
        )
        # Υποχρεωτικά μαθήματα του ίδιου εξαμήνου δεν επιτρέπεται να επικαλύπτονται.
        # Ο φοιτητής της ομάδας k παρακολουθεί τη θεωρία και το εργαστήριο της ομάδας k.
        if course.elective is not True:
            key = (program_id, course.semester)
            if is_lab:
                groups[key + (s.group_no,)].append(s.pk)
            else:
                groups[key + ("T",)].append(s.pk)

    theory = {k[:2]: v for k, v in groups.items() if k[2] == "T"}
    conflict_groups = []
    for key, ids in groups.items():
        if key[2] == "T":
            continue
        conflict_groups.append(ids + theory.get(key[:2], []))
    conflict_groups.extend(theory.values())

    availability = {}
    submitted = TeacherSubmission.objects.filter(
        timetable=timetable, status="submitted"
    ).values_list("staffmember_id", flat=True)
    for staff_id in submitted:
        availability[staff_id] = {}
    for a in SlotAvailability.objects.filter(
        slot__timetable=timetable,
        slot__blocked=False,
        staffmember_id__in=list(availability),
    ):
        availability[a.staffmember_id][a.slot_id] = a.preferred

    return {
        "slots": [
            {
                "id": s.pk,
                "day": s.day,
                "start": minutes(s.start_time),
                "end": minutes(s.end_time),
            }
            for s in slots
        ],
        "rooms": rooms,
        "sessions": sessions,
        "availability": availability,
        "conflict_groups": conflict_groups,
        "missing": missing,
    }


def verify_timetable(timetable):
    """Ανεξάρτητος έλεγχος των αποθηκευμένων τοποθετήσεων. Επιστρέφει λίστα παραβιάσεων."""
    problem = build_problem(timetable)
    placements = {
        e.session_id: {"room": e.room_id, "slot": e.slot_id}
        for e in timetable.entries.all()
    }
    known = {s["id"] for s in problem["sessions"]}
    placements = {k: v for k, v in placements.items() if k in known}
    return solver.check_placements(problem, placements)


def _run_solve(timetable_id, time_limit):
    timetable = Timetable.objects.get(pk=timetable_id)
    try:
        problem = build_problem(timetable)
        if not problem["sessions"]:
            raise ValueError(
                _("Δεν υπάρχουν διαλέξεις ή εργαστήρια. Κάνε πρώτα συγχρονισμό.")
            )
        if problem["missing"]:
            raise ValueError(
                _(
                    "Λείπει ο αριθμός φοιτητών για: %(items)s. "
                    "Συμπλήρωσέ τον από «Φοιτητές ανά εξάμηνο»."
                )
                % {"items": "; ".join(problem["missing"])}
            )
        result = solver.solve(problem, time_limit=time_limit)
        messages = list(result["messages"])
        if result["invalid_locked"]:
            labels = {s["id"]: s["label"] for s in problem["sessions"]}
            messages.append(
                _(
                    "Οι κλειδωμένες τοποθετήσεις δεν είναι πια έγκυρες (λύσε το κλείδωμα): %(items)s"
                )
                % {"items": ", ".join(labels[i] for i in result["invalid_locked"])}
            )
        if result["placements"]:
            locked_ids = {s["id"] for s in problem["sessions"] if s["locked"]}
            with transaction.atomic():
                timetable.entries.all().delete()
                TimetableEntry.objects.bulk_create(
                    [
                        TimetableEntry(
                            timetable=timetable,
                            session_id=sid,
                            room_id=p["room"],
                            slot_id=p["slot"],
                            locked=sid in locked_ids,
                        )
                        for sid, p in result["placements"].items()
                    ]
                )
            bad = solver.check_placements(problem, result["placements"])
            if bad:
                messages.append(
                    _("ΠΡΟΣΟΧΗ, ο έλεγχος βρήκε παραβιάσεις: %(items)s")
                    % {"items": "; ".join(bad[:10])}
                )
        timetable.solve_status = result["status"]
        timetable.solve_objective = result["objective"]
    except Exception as exc:  # noqa: BLE001 - το μήνυμα εμφανίζεται στη γραμματεία
        timetable.solve_status = "ERROR"
        timetable.solve_objective = None
        messages = [str(exc)]
    timetable.solve_message = "\n".join(messages)
    timetable.solved_at = timezone.now()
    timetable.solve_running = False
    timetable.save(
        update_fields=[
            "solve_status",
            "solve_objective",
            "solve_message",
            "solved_at",
            "solve_running",
        ]
    )


def publish_problems(timetable):
    """Λόγοι που εμποδίζουν την οριστικοποίηση. Κενή λίστα = μπορεί να δημοσιευτεί."""
    problems = []
    if timetable.solve_running:
        problems.append(_("Ο solver τρέχει ακόμη."))
    total = timetable.sessions.count()
    placed = timetable.entries.count()
    if total == 0:
        problems.append(_("Δεν υπάρχουν διαλέξεις ή εργαστήρια."))
    elif placed < total:
        problems.append(
            _("Έχουν τοποθετηθεί %(placed)s από %(total)s. Τρέξε τον solver.")
            % {"placed": placed, "total": total}
        )
    if placed:
        problems.extend(verify_timetable(timetable)[:10])
    return problems


@shared_task
def solve_timetable(timetable_id, time_limit=60, language=None):
    with override(language or settings.LANGUAGE_CODE):
        _run_solve(timetable_id, time_limit)
