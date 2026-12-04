from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView
from myprofile.checks import is_department_secreteriat

from ..models import DAY_CHOICES, CourseSession, Timetable
from .common import SecretariatMixin, TeacherMixin, get_scoped, scope_programs

GRID_COLORS = [
    "#cfe8ff",
    "#ffe2c6",
    "#d8f3dc",
    "#f9d5e5",
    "#e8dff5",
    "#fff3b0",
    "#d0f0ef",
    "#fde2e4",
    "#e2ece9",
    "#dfe7fd",
]


SCHEDULE_MODES = [
    ("semester", _("Ανά εξάμηνο")),
    ("room", _("Ανά αίθουσα")),
    ("teacher", _("Ανά διδάσκοντα")),
]


def build_grid(timetable, entries):
    """Πλέγμα ημέρες × ώρες. Κάθε συνεδρία εμφανίζεται σε όλα τα slots που καλύπτει."""
    slots = list(timetable.slots.all())
    per_day = {}
    for s in slots:
        per_day.setdefault(s.day, []).append(s)
    days = sorted(per_day)
    times = sorted({(s.start_time, s.end_time) for s in slots})
    existing = {(s.day, s.start_time) for s in slots}
    blocked = {(s.day, s.start_time) for s in slots if s.blocked}
    cells = {}
    for e in entries:
        day_slots = per_day[e.slot.day]
        start = next(i for i, s in enumerate(day_slots) if s.pk == e.slot_id)
        session = e.session
        if session.kind == CourseSession.LAB:
            kind = f"{session.kind_label()} {session.group_text()}"
        else:
            kind = session.kind_label()
        for k in range(session.n_slots):
            sl = day_slots[start + k]
            cells.setdefault((sl.day, sl.start_time), []).append(
                {
                    "first": k == 0,
                    "color": GRID_COLORS[session.course_id % len(GRID_COLORS)],
                    "title": session.course_label(),
                    "kind": kind,
                    "room": e.room.name,
                    "teachers": session.instructors_text(),
                }
            )
    day_names = dict(DAY_CHOICES)
    rows = []
    for a, b in times:
        rows.append(
            {
                "label": f"{a:%H:%M}–{b:%H:%M}",
                "cells": [
                    {
                        "items": cells.get((d, a), []),
                        "exists": (d, a) in existing,
                        "blocked": (d, a) in blocked,
                    }
                    for d in days
                ],
            }
        )
    return {"days": [day_names[d] for d in days], "rows": rows}


def entries_queryset(timetable):
    return timetable.entries.select_related(
        "session", "session__course", "session__course__program", "room", "slot"
    ).prefetch_related("session__instructors")


class ScheduleTimetableList(
    LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, TemplateView
):
    """Λίστα ωρολογίων για προβολή: η γραμματεία τμήματος τα βλέπει όλα, η γραμματεία προγράμματος μόνο τα δημοσιευμένα."""

    template_name = "timetabling/schedule_timetables.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        timetables = Timetable.objects.sc_filter(user=user)
        if not is_department_secreteriat(user):
            timetables = timetables.filter(status=Timetable.PUBLISHED)
        context["items"] = [
            {
                "label": t.label(),
                "department": t.department,
                "status": t.status_label(),
                "url": reverse("timetabling:schedule", args=[t.pk]),
            }
            for t in timetables.distinct()
        ]
        dept = is_department_secreteriat(user)
        context["title"] = (
            _("Πίνακας ωρολογίου") if dept else _("Ωρολόγιο προγράμματος")
        )
        context["intro"] = (
            _(
                "Διάλεξε περίοδο για να δεις το πρόγραμμα ανά εξάμηνο, αίθουσα ή διδάσκοντα. Φαίνονται και τα μη δημοσιευμένα."
            )
            if dept
            else _("Εδώ φαίνονται τα δημοσιευμένα ωρολόγια των προγραμμάτων σου.")
        )
        context["empty_text"] = (
            _("Δεν υπάρχουν ωρολόγια. Δημιούργησε ένα από τις «Περιόδους ωρολογίου».")
            if dept
            else _("Δεν έχει δημοσιευτεί ακόμη ωρολόγιο πρόγραμμα.")
        )
        return context


def secretariat_selection(request, pk):
    """Κοινή λογική προβολής και export για τις γραμματείες: (ωρολόγιο, mode, options, selected, entries)."""
    timetable = get_scoped(request, Timetable, pk)
    if timetable.status != Timetable.PUBLISHED and not is_department_secreteriat(
        request.user
    ):
        raise PermissionDenied
    programs = scope_programs(request, timetable)
    entries = list(
        entries_queryset(timetable).filter(session__course__program__in=programs)
    )

    mode = request.GET.get("mode", "semester")
    if mode not in dict(SCHEDULE_MODES):
        mode = "semester"

    if mode == "semester":
        names = {p.pk: str(p) for p in programs}
        pairs = sorted(
            {
                (e.session.course.program_id, int(e.session.course.semester))
                for e in entries
            }
        )
        options = [(f"{p}-{s}", f"{names[p]} · {_('εξάμηνο')} {s}") for p, s in pairs]
    elif mode == "room":
        rooms = {e.room_id: e.room.name for e in entries}
        options = [
            (str(pk), name) for pk, name in sorted(rooms.items(), key=lambda kv: kv[1])
        ]
    else:
        people = {i.pk: i for e in entries for i in e.session.instructors.all()}
        options = [
            (str(i.pk), i.display_name or str(i))
            for i in sorted(people.values(), key=lambda i: (i.surname, i.given_name))
        ]

    values = [value for value, _label in options]
    selected = request.GET.get("item")
    if selected not in values:
        selected = values[0] if values else None

    if mode == "semester" and selected:
        program_id, semester = (int(x) for x in selected.split("-"))
        entries = [
            e
            for e in entries
            if e.session.course.program_id == program_id
            and int(e.session.course.semester) == semester
        ]
    elif mode == "room" and selected:
        entries = [e for e in entries if str(e.room_id) == selected]
    elif mode == "teacher" and selected:
        entries = [
            e
            for e in entries
            if any(str(i.pk) == selected for i in e.session.instructors.all())
        ]
    return timetable, mode, options, selected, entries


class ScheduleView(
    LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/schedule.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable, mode, options, selected, entries = secretariat_selection(
            self.request, self.kwargs["pk"]
        )
        user = self.request.user
        dept = is_department_secreteriat(user)
        from_solve = dept and self.request.GET.get("from") == "solve"
        context.update(
            {
                "timetable": timetable,
                "mode": mode,
                "modes": SCHEDULE_MODES,
                "options": options,
                "selected": selected,
                "grid": build_grid(timetable, entries) if selected else None,
                "export_url": reverse(
                    "timetabling:schedule_export", args=[timetable.pk]
                )
                + "?"
                + urlencode({"mode": mode, "item": selected or ""}),
                "pdf_url": reverse("timetabling:schedule_pdf", args=[timetable.pk])
                + "?"
                + urlencode({"mode": mode, "item": selected or ""}),
                "heading": _("Πίνακας ωρολογίου")
                if dept
                else _("Ωρολόγιο προγράμματος"),
                "from_param": "solve" if from_solve else "",
                "is_draft": timetable.status != Timetable.PUBLISHED,
                "entry_list_url": reverse("timetabling:entry_list", args=[timetable.pk])
                if dept
                else "",
                "back_url": reverse("timetabling:entry_list", args=[timetable.pk])
                if from_solve
                else reverse("timetabling:schedule_timetables"),
            }
        )
        return context


class MyScheduleList(
    LoginRequiredMixin, TeacherMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/schedule_timetables.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetables = Timetable.objects.filter(
            status=Timetable.PUBLISHED, sessions__instructors=self.staff()
        ).distinct()
        context["items"] = [
            {
                "label": t.label(),
                "department": t.department,
                "status": t.status_label(),
                "url": reverse("timetabling:my_schedule", args=[t.pk]),
            }
            for t in timetables
        ]
        context["title"] = _("Το πρόγραμμα διδασκαλίας μου")
        context["intro"] = _(
            "Εδώ φαίνονται τα δημοσιευμένα ωρολόγια στα οποία διδάσκεις."
        )
        context["empty_text"] = _(
            "Δεν έχει δημοσιευτεί ακόμη ωρολόγιο με διδασκαλίες σου."
        )
        return context


class MySchedule(LoginRequiredMixin, TeacherMixin, UserPassesTestMixin, TemplateView):
    template_name = "timetabling/schedule.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        staff = self.staff()
        timetable = (
            Timetable.objects.filter(
                pk=self.kwargs["pk"],
                status=Timetable.PUBLISHED,
                sessions__instructors=staff,
            )
            .distinct()
            .first()
        )
        if timetable is None:
            raise Http404
        entries = list(entries_queryset(timetable).filter(session__instructors=staff))
        context.update(
            {
                "timetable": timetable,
                "mode": "mine",
                "modes": [],
                "options": [],
                "selected": None,
                "grid": build_grid(timetable, entries),
                "back_url": reverse("timetabling:my_schedules"),
                "export_url": reverse(
                    "timetabling:my_schedule_export", args=[timetable.pk]
                ),
                "pdf_url": reverse("timetabling:my_schedule_pdf", args=[timetable.pk]),
                "heading": _("Το πρόγραμμα διδασκαλίας μου"),
                "from_param": "",
                "is_draft": False,
                "entry_list_url": "",
            }
        )
        return context
