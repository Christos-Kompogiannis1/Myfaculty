from core.views import GenericListView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView
from myprofile.checks import is_internal_staff_member
from myprofile.models import StaffMember

from ..models import ProgramTimeWindow, SlotAvailability, TeacherSubmission, Timetable
from ..preflight import teacher_problems
from ..tasks import build_problem
from .common import DAY_NAMES, flash

PALETTE = ["#cfe6ff", "#ffe0b8", "#d4f0cc", "#f1d4f5", "#fff2a8", "#d8dcff"]


class StaffMixin:
    """Μόνο εσωτερικά μέλη ΔΕΠ."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and is_internal_staff_member(user)

    def get_staffmember(self):
        return get_object_or_404(StaffMember, user=self.request.user)

    def get_submission(self):
        if not hasattr(self, "_submission"):
            self._submission = get_object_or_404(
                TeacherSubmission.objects.select_related("timetable", "staffmember"),
                pk=self.kwargs["pk"],
                staffmember=self.get_staffmember(),
            )
        return self._submission


class AvailabilityList(StaffMixin, GenericListView):
    model = TeacherSubmission
    table_id = "submissions"
    table_title = _("Δήλωση διαθεσιμότητας")
    table_order = "[]"
    create_button = False
    update_buttons = False
    extra_buttons = True
    extra_url = "timetabling:availability_detail"
    extra_text = _("Άνοιγμα")
    extra_button_icon = "open_in_new"
    empty_text = _("Δεν υπάρχει περίοδος ωρολογίου στην οποία να συμμετέχετε.")
    fields = ["timetable_label", "status_label", "deadline_text"]
    headers = {
        "timetable_label": _("Περίοδος"),
        "status_label": _("Η δήλωσή μου"),
        "deadline_text": _("Προθεσμία"),
    }

    def get_queryset(self):
        return (
            TeacherSubmission.objects.filter(staffmember=self.get_staffmember())
            .select_related("timetable")
            .order_by("-timetable__start_year", "timetable__period")
        )


class AvailabilityDetail(
    LoginRequiredMixin, StaffMixin, UserPassesTestMixin, TemplateView
):
    """Πλέγμα δήλωσης διαθεσιμότητας (GET) και αποθήκευση/υποβολή (POST)."""

    template_name = "timetabling/availability_detail.html"

    def allowed_for(self, submission):
        """(προγράμματα του διδάσκοντα, επιτρεπτά slot ids ανά πρόγραμμα, ένωση των slot ids)."""
        if not hasattr(self, "_allowed"):
            timetable = submission.timetable
            programs = timetable.programs_for(submission.staffmember)
            allowed = {
                p.pk: set(
                    ProgramTimeWindow.allowed_slots(timetable, p).values_list(
                        "pk", flat=True
                    )
                )
                for p in programs
            }
            union = set().union(*allowed.values())
            self._allowed = (programs, allowed, union)
        return self._allowed

    def get_context_data(self, **kwargs):
        selections = kwargs.pop("selections", None)
        error = kwargs.pop("error", None)
        comment = kwargs.pop("comment", None)
        error_items = kwargs.pop("error_items", None)
        context = super().get_context_data(**kwargs)
        submission = self.get_submission()
        timetable = submission.timetable
        programs, allowed, union = self.allowed_for(submission)
        colors = {p.pk: PALETTE[i % len(PALETTE)] for i, p in enumerate(programs)}

        if selections is None:
            selections = {
                a.slot_id: (2 if a.preferred else 1)
                for a in SlotAvailability.objects.filter(
                    slot__timetable=timetable, staffmember=submission.staffmember
                )
            }

        slots = list(timetable.slots.all())
        days = sorted({s.day for s in slots})
        times = sorted({s.start_time for s in slots})
        lookup = {(s.day, s.start_time): s for s in slots}

        def make_cell(slot):
            if slot is None:
                return None
            ids = [p.pk for p in programs if slot.pk in allowed[p.pk]]
            return {
                "slot": slot,
                "enabled": bool(ids),
                "state": selections.get(slot.pk, 0) if ids else 0,
                "colors": [colors[i] for i in ids],
            }

        context["submission"] = submission
        context["timetable"] = timetable
        context["editable"] = timetable.status == Timetable.COLLECTING
        context["day_labels"] = [DAY_NAMES[d] for d in days]
        context["rows"] = [
            {"time": t, "cells": [make_cell(lookup.get((d, t))) for d in days]}
            for t in times
        ]
        context["legend"] = [{"name": str(p), "color": colors[p.pk]} for p in programs]
        context["no_programs"] = not programs
        context["comment"] = submission.comment if comment is None else comment
        context["error"] = error
        context["detail_url"] = reverse(
            "timetabling:availability_detail", args=[submission.pk]
        )
        context["back_url"] = reverse("timetabling:availability_list")
        context["hint"] = _(
            "Πάτησε ένα κελί για να αλλάξει: ✓ διαθέσιμος/η, ★ προτιμώ, "
            "χωρίς σήμανση = δεν είμαι διαθέσιμος/η. "
            "Τα γκρι κελιά δεν χρησιμοποιούνται για τα μαθήματά σου."
        )
        context["closed_hint"] = _(
            "Η συλλογή δηλώσεων δεν είναι ανοιχτή: δεν μπορείς να αλλάξεις τη δήλωσή σου."
        )
        context["no_programs_hint"] = _(
            "Δεν έχετε ενεργά μαθήματα σε αυτή την περίοδο."
        )
        context["flashes"] = self.request.session.pop("timetabling_flash", [])
        context["is_submitted"] = submission.status == TeacherSubmission.SUBMITTED
        context["error_items"] = error_items
        return context

    def post(self, request, *args, **kwargs):
        submission = self.get_submission()
        timetable = submission.timetable
        if timetable.status != Timetable.COLLECTING:
            raise PermissionDenied
        programs, allowed, union = self.allowed_for(submission)

        # Μετράνε μόνο slots που επιτρέπονται στον διδάσκοντα
        selections = {}
        for slot_id in union:
            value = request.POST.get(f"slot_{slot_id}")
            if value in ("1", "2"):
                selections[slot_id] = int(value)
        comment = request.POST.get("comment", "").strip()[:1000]
        action = request.POST.get("action")

        if action == "submit" and not selections:
            context = self.get_context_data(
                selections=selections,
                comment=comment,
                error=_(
                    "Δεν έχετε επιλέξει κανένα slot διαθεσιμότητας. "
                    "Επιλέξτε τουλάχιστον ένα πριν την υποβολή."
                ),
            )
            return self.render_to_response(context)
        if action == "submit":
            problems = teacher_problems(
                build_problem(timetable), submission.staffmember.pk, set(selections)
            )
            if problems:
                context = self.get_context_data(
                    selections=selections,
                    comment=comment,
                    error=_(
                        "Η δήλωση δεν υποβλήθηκε: οι ώρες που διάλεξες δεν αρκούν για τα μαθήματά σου. "
                        "Το πρόχειρο μπορείς να το αποθηκεύσεις κανονικά."
                    ),
                    error_items=problems,
                )
                return self.render_to_response(context)
        with transaction.atomic():
            SlotAvailability.objects.filter(
                slot__timetable=timetable, staffmember=submission.staffmember
            ).delete()
            SlotAvailability.objects.bulk_create(
                [
                    SlotAvailability(
                        slot_id=slot_id,
                        staffmember=submission.staffmember,
                        preferred=(state == 2),
                    )
                    for slot_id, state in selections.items()
                ]
            )
            submission.comment = comment
            submission.save(update_fields=["comment"])
            if action == "submit":
                submission.mark_submitted()
        flash(
            request,
            _(
                "Η δήλωση υποβλήθηκε. Μπορείς να την αλλάξεις μέχρι να κλείσει η συλλογή."
            )
            if action == "submit"
            else _(
                "Το πρόχειρο αποθηκεύτηκε, αλλά η δήλωση δεν έχει υποβληθεί. "
                "Πάτησε «Υποβολή» για να ληφθεί υπόψη."
            ),
        )
        return redirect("timetabling:availability_detail", pk=submission.pk)
