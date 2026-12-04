from core.views import ScopedDeleteView, ScopedSecListView, ScopedSecUpdateView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView, TemplateView, View

from ..forms import (
    ProgramTimeWindowForm,
    SlotGenerateForm,
    TimetableCreateForm,
    TimetableForm,
    WindowGenerateForm,
)

from ..models import (
    CohortSize,
    ProgramTimeWindow,
    TeacherSubmission,
    TimeSlot,
    Timetable,
)
from ..notifications import send_declaration_emails, send_publication_emails
from ..tasks import publish_problems
from .common import (
    DAY_NAMES,
    DepartmentSecretariatMixin,
    detail_url,
    flash,
    flash_mail,
    get_scoped,
)


class TimetableList(DepartmentSecretariatMixin, ScopedSecListView):
    model = Timetable
    table_id = "timetables"
    table_title = _("Περίοδοι ωρολογίου")
    table_order = "[]"
    create_text = _("Νέα περίοδος")
    create_url = "timetabling:timetable_create"
    update_buttons = False
    extra_buttons = True
    extra_url = "timetabling:timetable_detail"
    extra_text = _("Διαχείριση")
    extra_button_icon = "open_in_new"
    empty_text = _("Δεν έχει δημιουργηθεί καμία περίοδος ωρολογίου")
    fields = ["label", "department", "status_label", "deadline_text", "slot_count"]
    headers = {
        "label": _("Περίοδος"),
        "department": _("Τμήμα"),
        "status_label": _("Κατάσταση"),
        "deadline_text": _("Προθεσμία δηλώσεων"),
        "slot_count": _("Αριθμός slots"),
    }


class TimetableCreate(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, FormView
):
    template_name = "core/show_object.html"
    form_class = TimetableCreateForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["headline"] = _("Νέα περίοδος ωρολογίου")
        context["back_url"] = reverse("timetabling:timetable_list")
        return context

    def form_valid(self, form):
        timetable = form.save()
        return redirect("timetabling:timetable_detail", pk=timetable.pk)


TABS = [
    ("general", _("Γενικά"), "info"),
    ("setup", _("Ωράριο και κανόνες"), "schedule"),
    ("data", _("Δεδομένα"), "database"),
    ("declarations", _("Δηλώσεις διδασκόντων"), "how_to_reg"),
    ("solve", _("Επίλυση και δημοσίευση"), "calendar_month"),
]


class TimetableDetail(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/timetable_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        tab = self.request.GET.get("tab")
        if tab not in {t[0] for t in TABS}:
            tab = "general"
        context["timetable"] = timetable
        context["tab"] = tab
        context["tabs"] = [
            {"key": k, "label": label, "icon": icon, "url": detail_url(timetable.pk, k)}
            for k, label, icon in TABS
        ]
        context["timetable_url"] = detail_url(timetable.pk)
        context["setup_url"] = detail_url(timetable.pk, "setup")
        context["back_url"] = reverse("timetabling:timetable_list")
        context["flashes"] = self.request.session.pop("timetabling_flash", [])
        context["mail_summary"] = self.request.session.pop("timetabling_mail", None)
        context["can_open"] = timetable.status == Timetable.DRAFT
        context["can_close"] = timetable.status == Timetable.COLLECTING

        if tab == "setup":
            slots = list(timetable.slots.all())
            days = sorted({s.day for s in slots})
            times = sorted({s.start_time for s in slots})
            lookup = {(s.day, s.start_time): s for s in slots}
            context["day_labels"] = [DAY_NAMES[d] for d in days]
            context["rows"] = [
                {"time": t, "cells": [lookup.get((d, t)) for d in days]} for t in times
            ]
            context["windows"] = timetable.windows.select_related("program")
            context["slots_locked"] = timetable.slots_locked()
            context["locked_hint"] = _(
                "Η δημιουργία και η διαγραφή slots κλειδώνουν όταν ανοίξουν οι δηλώσεις. "
                "Το μπλοκάρισμα ενός slot παραμένει διαθέσιμο."
            )
            context["slots_hint"] = _(
                "Πάτησε ένα slot για να το μπλοκάρεις ή να το ξεμπλοκάρεις. "
                "Τα μπλοκαρισμένα slots (✕) δεν χρησιμοποιούνται από τον solver."
            )
            context["rules_hint"] = _(
                "Χωρίς κανόνες επιτρέπονται όλα τα slots. "
                "Ο κανόνας ενός προγράμματος αντικαθιστά τον κανόνα του τύπου του."
            )
            context["confirm_clear"] = _("Να διαγραφούν όλα τα slots;")
        elif tab == "data":
            context["sessions_count"] = timetable.sessions.count()
            context["cohorts_needed"] = len(timetable.cohort_rows())
            context["cohorts_filled"] = timetable.cohorts.count()
        elif tab == "declarations":
            submissions = timetable.submissions.select_related("staffmember")
            context["submissions"] = submissions
            context["submitted_count"] = submissions.filter(
                status=TeacherSubmission.SUBMITTED
            ).count()
            context["eligible_count"] = timetable.eligible_teachers().count()
        elif tab == "solve":
            context["sessions_count"] = timetable.sessions.count()
            context["placed_count"] = timetable.entries.count()
        return context


class TimetableUpdate(DepartmentSecretariatMixin, ScopedSecUpdateView):
    model = Timetable
    form_class = TimetableForm
    success_url = "timetabling:timetable_list"
    headline = _("Στοιχεία ωρολογίου")
    delete_url = "timetabling:timetable_delete"


class TimetableDelete(
    LoginRequiredMixin,
    DepartmentSecretariatMixin,
    UserPassesTestMixin,
    ScopedDeleteView,
):
    model = Timetable
    success_url = "timetabling:timetable_list"


class TimetableGenerate(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, FormView
):
    template_name = "core/show_object.html"
    form_class = SlotGenerateForm

    def get_timetable(self):
        if not hasattr(self, "_timetable"):
            self._timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        return self._timetable

    def get_form_kwargs(self):
        timetable = self.get_timetable()
        if timetable.slots_locked():
            raise PermissionDenied
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["timetable"] = timetable
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = self.get_timetable()
        context["headline"] = (
            f"{_('Δημιουργία slots')}: {timetable.label()} ({timetable.slot_minutes}′)"
        )
        context["back_url"] = reverse(
            "timetabling:timetable_detail", args=[timetable.pk]
        )
        return context

    def form_valid(self, form):
        form.save()
        flash(self.request, _("Τα slots δημιουργήθηκαν."))
        return redirect(detail_url(self.get_timetable().pk, "setup"))


class TimetableClear(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    http_method_names = ["post"]

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        if timetable.slots_locked():
            raise PermissionDenied
        timetable.slots.all().delete()
        flash(request, _("Όλα τα slots διαγράφηκαν."))
        return redirect(detail_url(timetable.pk, "setup"))


class TimetableStatus(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    """Αλλαγές κατάστασης: συλλογή δηλώσεων, έλεγχος, οριστικοποίηση."""

    http_method_names = ["post"]

    def post(self, request, pk, target):
        timetable = get_scoped(request, Timetable, pk)
        status = timetable.status
        tab = None
        if target == Timetable.COLLECTING and status == Timetable.DRAFT:
            timetable.open_declarations()
            url = request.build_absolute_uri(reverse("timetabling:availability_list"))
            flash_mail(request, *send_declaration_emails(timetable, url))
            flash(
                request, _("Οι δηλώσεις άνοιξαν. Το ωράριο και οι κανόνες κλείδωσαν.")
            )
            tab = "declarations"
        elif target == Timetable.DRAFT and status == Timetable.COLLECTING:
            timetable.close_declarations()
            flash(
                request, _("Οι δηλώσεις έκλεισαν. Μπορείς να προχωρήσεις στην επίλυση.")
            )
            tab = "declarations"
        elif target == Timetable.REVIEW and status in (
            Timetable.DRAFT,
            Timetable.COLLECTING,
            Timetable.PUBLISHED,
        ):
            timetable.status = Timetable.REVIEW
            timetable.save(update_fields=["status"])
            flash(
                request, _("Το ωρολόγιο πέρασε σε έλεγχο. Η συλλογή δηλώσεων έκλεισε.")
            )
            return redirect("timetabling:entry_list", pk=timetable.pk)
        elif target == Timetable.PUBLISHED and status == Timetable.REVIEW:
            problems = publish_problems(timetable)
            if problems:
                request.session["timetabling_publish_errors"] = problems
            else:
                timetable.status = Timetable.PUBLISHED
                timetable.save(update_fields=["status"])
                url = request.build_absolute_uri(reverse("timetabling:my_schedules"))
                flash(
                    request, _("Το πρόγραμμα οριστικοποιήθηκε και είναι πλέον ορατό.")
                )
                flash_mail(request, *send_publication_emails(timetable, url))
            return redirect("timetabling:entry_list", pk=timetable.pk)
        return redirect(detail_url(timetable.pk, tab))


class SendReminder(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    http_method_names = ["post"]

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        if timetable.status != Timetable.COLLECTING:
            raise PermissionDenied
        url = request.build_absolute_uri(reverse("timetabling:availability_list"))
        flash_mail(request, *send_declaration_emails(timetable, url, reminder=True))
        return redirect(detail_url(timetable.pk, "declarations"))


class SlotToggle(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    http_method_names = ["post"]

    def post(self, request, pk):
        slot = get_object_or_404(TimeSlot.objects.select_related("timetable"), pk=pk)
        slot.timetable.in_scope_or_403(request.user)
        slot.blocked = not slot.blocked
        slot.save(update_fields=["blocked"])
        return redirect(detail_url(slot.timetable_id, "setup"))


class WindowCreate(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, FormView
):
    template_name = "core/show_object.html"
    form_class = WindowGenerateForm

    def get_timetable(self):
        if not hasattr(self, "_timetable"):
            self._timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        return self._timetable

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["timetable"] = self.get_timetable()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = self.get_timetable()
        context["headline"] = f"{_('Νέος κανόνας ωραρίου')}: {timetable.label()}"
        context["back_url"] = reverse(
            "timetabling:timetable_detail", args=[timetable.pk]
        )
        return context

    def form_valid(self, form):
        created = form.save()
        flash(
            self.request,
            _("Δημιουργήθηκαν %(n)s κανόνες ωραρίου.") % {"n": created},
        )
        return redirect(detail_url(self.get_timetable().pk, "setup"))


class WindowUpdate(DepartmentSecretariatMixin, ScopedSecUpdateView):
    model = ProgramTimeWindow
    form_class = ProgramTimeWindowForm
    success_url = "timetabling:timetable_list"
    headline = _("Κανόνας ωραρίου")
    delete_url = "timetabling:window_delete"


class WindowDelete(
    LoginRequiredMixin,
    DepartmentSecretariatMixin,
    UserPassesTestMixin,
    ScopedDeleteView,
):
    model = ProgramTimeWindow
    success_url = "timetabling:timetable_list"


class CohortEdit(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/cohort_edit.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        values = {
            (c.program_id, c.semester): c.students for c in timetable.cohorts.all()
        }
        context["timetable"] = timetable
        context["rows"] = [
            {
                "program": program,
                "semester": semester,
                "name": f"c_{program.pk}_{semester}",
                "value": values.get((program.pk, semester), ""),
            }
            for program, semester in timetable.cohort_rows()
        ]
        context["editable"] = timetable.status != Timetable.PUBLISHED
        context["back_url"] = detail_url(timetable.pk, "data")
        context["missing_count"] = sum(1 for r in context["rows"] if r["value"] == "")
        context["flashes"] = self.request.session.pop("timetabling_flash", [])
        return context

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        if timetable.status == Timetable.PUBLISHED:
            raise PermissionDenied
        for program, semester in timetable.cohort_rows():
            raw = request.POST.get(f"c_{program.pk}_{semester}", "").strip()
            if raw.isdigit():
                CohortSize.objects.update_or_create(
                    timetable=timetable,
                    program=program,
                    semester=semester,
                    defaults={"students": int(raw)},
                )
            elif raw == "":
                CohortSize.objects.filter(
                    timetable=timetable, program=program, semester=semester
                ).delete()
        flash(request, _("Οι αριθμοί φοιτητών αποθηκεύτηκαν."))
        return redirect("timetabling:cohort_edit", pk=timetable.pk)
