from core.views import ScopedSecListView, ScopedSecUpdateView
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView, View
from myprofile.checks import is_department_secreteriat

from ..forms import SessionForm
from ..models import CourseSession, Timetable
from .common import SecretariatMixin, detail_url, flash, get_scoped, scope_programs

PROBLEMS_SHOWN = 25


def sessions_back_url(user, timetable):
    """Η γραμματεία τμήματος μπαίνει από το ωρολόγιο, η γραμματεία προγράμματος από τη λίστα."""
    if is_department_secreteriat(user):
        return detail_url(timetable.pk, "data")
    return reverse("timetabling:session_timetables")


class SessionTimetableList(SecretariatMixin, ScopedSecListView):
    model = Timetable
    table_id = "session-timetables"
    table_title = _("Διδάσκοντες μαθημάτων ανά περίοδο")
    table_order = "[]"
    create_button = False
    update_buttons = False
    extra_buttons = True
    extra_url = "timetabling:session_list"
    extra_text = _("Άνοιγμα")
    extra_button_icon = "list"
    empty_text = _("Δεν υπάρχουν περίοδοι ωρολογίου")
    fields = ["label", "department", "status_label"]
    headers = {
        "label": _("Περίοδος"),
        "department": _("Τμήμα"),
        "status_label": _("Κατάσταση"),
    }


class SessionList(
    LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/session_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        programs = scope_programs(self.request, timetable)
        sessions = (
            timetable.sessions.filter(course__program__in=programs)
            .select_related("course", "course__program", "timetable")
            .prefetch_related("instructors")
            .order_by(
                "course__program_id",
                "course__semester",
                "course__code_gr",
                "kind",
                "group_no",
            )
        )
        problems = timetable.session_problems(programs)
        context["timetable"] = timetable
        context["sessions"] = sessions
        context["editable"] = timetable.sessions_editable()
        context["problems"] = problems[:PROBLEMS_SHOWN]
        context["more_problems"] = max(0, len(problems) - PROBLEMS_SHOWN)
        context["summary"] = self.request.session.pop("timetabling_sync", None)
        context["back_url"] = sessions_back_url(self.request.user, timetable)
        context["flashes"] = self.request.session.pop("timetabling_flash", [])
        context["sync_confirm"] = (
            _(
                "Οι διαλέξεις και τα εργαστήρια θα δημιουργηθούν, θα ενημερωθούν ή θα διαγραφούν "
                "ώστε να ταιριάζουν με τα μαθήματα. Αν υπάρχει ήδη αποτέλεσμα, ίσως χρειαστεί "
                "να ξανατρέξεις τον solver. Συνέχεια;"
            )
            if sessions
            else ""
        )
        return context


class SessionSync(LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        programs = scope_programs(request, timetable)
        if not timetable.sessions_editable():
            raise PermissionDenied
        result = timetable.sync_sessions(programs)
        request.session["timetabling_sync"] = {
            key: result[key] for key in ("created", "updated", "deleted")
        }
        return redirect("timetabling:session_list", pk=timetable.pk)


class SessionUpdate(SecretariatMixin, ScopedSecUpdateView):
    model = CourseSession
    form_class = SessionForm
    success_url = "timetabling:session_timetables"
    headline = _("Διδάσκοντες διάλεξης/εργαστηρίου")

    def form_valid(self, form):
        response = super().form_valid(form)
        flash(self.request, _("Οι διδάσκοντες αποθηκεύτηκαν."))
        return response

    def get_object(self, *args, **kwargs):
        obj = super().get_object(*args, **kwargs)
        if not obj.timetable.sessions_editable():
            raise PermissionDenied
        return obj

    def get_success_url(self):
        return reverse("timetabling:session_list", args=[self.object.timetable_id])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        session = self.object
        group = f" {session.group_no}" if session.kind == CourseSession.LAB else ""
        context["headline"] = (
            f"{session.course_label()} · {session.kind_label()}{group}"
        )
        context["back_url"] = self.get_success_url()
        return context
