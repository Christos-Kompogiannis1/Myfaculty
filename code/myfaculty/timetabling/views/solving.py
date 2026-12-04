from collections import Counter

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView, TemplateView, View

from ..forms import PlacementForm
from ..models import Timetable, TimetableEntry
from ..preflight import solve_preflight
from ..solver import check_placements
from ..tasks import build_problem, solve_timetable, verify_timetable
from .common import DepartmentSecretariatMixin, detail_url, flash, get_scoped


class SolveRun(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    http_method_names = ["post"]

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        if timetable.status == Timetable.PUBLISHED or timetable.solve_running:
            raise PermissionDenied
        try:
            limit = min(max(int(request.POST.get("time_limit", 60)), 5), 600)
        except ValueError:
            limit = 60
        Timetable.objects.filter(pk=timetable.pk).update(
            solve_running=True, solve_status="RUNNING"
        )
        solve_timetable.delay(timetable.pk, limit, get_language())
        flash(
            request,
            _("Ο solver ξεκίνησε. Η σελίδα ανανεώνεται αυτόματα μέχρι να τελειώσει."),
        )
        return redirect("timetabling:entry_list", pk=timetable.pk)


class EntryList(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, TemplateView
):
    template_name = "timetabling/entry_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
        slots = list(timetable.slots.all())
        position = {s.pk: i for i, s in enumerate(slots)}
        rows = []
        for e in timetable.entries.select_related(
            "session", "session__course", "session__course__program", "room", "slot"
        ).prefetch_related("session__instructors"):
            last = slots[position[e.slot_id] + e.session.n_slots - 1]
            rows.append(
                {
                    "entry": e,
                    "day": e.slot.get_day_display(),
                    "time": f"{e.slot.start_time:%H:%M}–{last.end_time:%H:%M}",
                    "sort": (e.slot.day, e.slot.start_time),
                }
            )
        rows.sort(key=lambda r: r["sort"])
        context["timetable"] = timetable
        context["rows"] = rows
        context["violations"] = verify_timetable(timetable) if rows else []
        context["editable"] = timetable.status != Timetable.PUBLISHED
        context["back_url"] = detail_url(timetable.pk, "solve")
        context["flashes"] = self.request.session.pop("timetabling_flash", [])
        locked_count = sum(1 for r in rows if r["entry"].locked)
        context["placed_count"] = len(rows)
        context["total_count"] = timetable.sessions.count()
        context["locked_count"] = locked_count
        context["preflight"] = (
            solve_preflight(timetable)
            if timetable.status != Timetable.PUBLISHED
            else None
        )
        context["solve_button"] = (
            _("Νέα δημιουργία") if rows else _("Δημιουργία προγράμματος")
        )
        context["confirm_text"] = (
            _(
                "Θα δημιουργηθεί νέο πρόγραμμα. Οι κλειδωμένες διαλέξεις θα μείνουν ακριβώς στη θέση τους "
                "και οι υπόλοιπες θα τοποθετηθούν ξανά. Συνέχεια;"
            )
            if rows
            else ""
        )
        context["help_items"] = [
            (
                "auto_fix_high",
                _(
                    "Δημιουργία / Νέα δημιουργία: ο solver τοποθετεί όλες τις διαλέξεις που δεν είναι κλειδωμένες."
                ),
            ),
            (
                "timer",
                _(
                    "Όριο χρόνου: μέγιστος χρόνος αναζήτησης σε δευτερόλεπτα. Περισσότερος χρόνος μπορεί να δώσει καλύτερο πρόγραμμα."
                ),
            ),
            (
                "lock",
                _(
                    "Κλειδαριά: η διάλεξη/το εργαστήριο μένει στην ίδια ημέρα, ώρα και αίθουσα όταν ξανατρέξει ο solver."
                ),
            ),
            ("lock_open", _("Ξεκλείδωτη: ο solver μπορεί να τη μετακινήσει.")),
            (
                "rule",
                _(
                    "Έλεγχος: μετά από κάθε λύση ένας ανεξάρτητος έλεγχος επιβεβαιώνει ότι δεν παραβιάζεται κανένας κανόνας."
                ),
            ),
            (
                "flag",
                _(
                    "Κατάσταση: Προς έλεγχο → Οριστικοποίηση. Μόνο το δημοσιευμένο πρόγραμμα το βλέπουν διδάσκοντες και γραμματείες προγραμμάτων."
                ),
            ),
        ]
        status = timetable.status
        context["can_review"] = status in (Timetable.DRAFT, Timetable.COLLECTING)
        context["can_publish"] = status == Timetable.REVIEW
        context["can_unpublish"] = status == Timetable.PUBLISHED
        context["publish_errors"] = self.request.session.pop(
            "timetabling_publish_errors", None
        )
        context["confirm_review"] = _(
            "Το ωρολόγιο περνά σε κατάσταση ελέγχου και η συλλογή δηλώσεων κλείνει. Συνέχεια;"
        )
        context["confirm_publish"] = _(
            "Το πρόγραμμα γίνεται οριστικό και εμφανίζεται στις γραμματείες προγραμμάτων και στους διδάσκοντες. Συνέχεια;"
        )
        context["confirm_unpublish"] = _(
            "Το πρόγραμμα θα κρυφτεί από διδάσκοντες και γραμματείες προγραμμάτων. Συνέχεια;"
        )
        return context


class EntryLock(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    http_method_names = ["post"]

    def post(self, request, pk):
        entry = get_object_or_404(
            TimetableEntry.objects.select_related("timetable"), pk=pk
        )
        timetable = get_scoped(request, Timetable, entry.timetable_id)
        if timetable.status == Timetable.PUBLISHED:
            raise PermissionDenied
        entry.locked = not entry.locked
        entry.save(update_fields=["locked"])
        return redirect("timetabling:entry_list", pk=timetable.pk)


class EntryBulkLock(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, View
):
    """Κλείδωμα / ξεκλείδωμα πολλών τοποθετήσεων μαζί."""

    http_method_names = ["post"]

    def post(self, request, pk):
        timetable = get_scoped(request, Timetable, pk)
        if timetable.status == Timetable.PUBLISHED:
            raise PermissionDenied
        ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
        lock = request.POST.get("action") == "lock"
        count = timetable.entries.filter(pk__in=ids).update(locked=lock)
        if lock:
            text = _("Κλειδώθηκαν %(n)s τοποθετήσεις.") % {"n": count}
        else:
            text = _("Ξεκλειδώθηκαν %(n)s τοποθετήσεις.") % {"n": count}
        flash(request, str(text))
        return redirect("timetabling:entry_list", pk=timetable.pk)


class EntryPlace(
    LoginRequiredMixin, DepartmentSecretariatMixin, UserPassesTestMixin, FormView
):
    """Η γραμματεία τοποθετεί (ή μετακινεί) μια συνεδρία όπου θέλει. Η τοποθέτηση κλειδώνεται,
    ώστε ο solver να τη σεβαστεί και να τοποθετήσει τα υπόλοιπα γύρω της."""

    template_name = "timetabling/entry_place.html"
    form_class = PlacementForm

    @property
    def timetable(self):
        if not hasattr(self, "_timetable"):
            self._timetable = get_scoped(self.request, Timetable, self.kwargs["pk"])
            if self._timetable.status == Timetable.PUBLISHED:
                raise PermissionDenied
        return self._timetable

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["timetable"] = self.timetable
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        session_id = self.request.GET.get("session", "")
        if session_id.isdigit():
            initial["session"] = int(session_id)
            entry = self.timetable.entries.filter(session_id=session_id).first()
            if entry:
                initial["slot"] = entry.slot_id
                initial["room"] = entry.room_id
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["timetable"] = self.timetable
        context["back_url"] = detail_url(self.timetable.pk, "solve")
        return context

    def form_valid(self, form):
        timetable = self.timetable
        if timetable.solve_running:
            form.add_error(
                None, _("Ο solver τρέχει αυτή τη στιγμή. Δοκίμασε ξανά όταν τελειώσει.")
            )
            return self.form_invalid(form)
        session = form.cleaned_data["session"]
        slot = form.cleaned_data["slot"]
        room = form.cleaned_data["room"]

        # Ελέγχουμε με τον ανεξάρτητο επαληθευτή τις κλειδωμένες τοποθετήσεις + τη νέα.
        # Μόνο οι νέες παραβιάσεις μετρούν· όσες υπήρχαν ήδη δεν μπλοκάρουν τη νέα τοποθέτηση.
        problem = build_problem(timetable)
        base = {
            e.session_id: {"room": e.room_id, "slot": e.slot_id}
            for e in timetable.entries.filter(locked=True).exclude(session=session)
        }
        before = Counter(check_placements(problem, base))
        after = check_placements(
            problem, {**base, session.pk: {"room": room.pk, "slot": slot.pk}}
        )
        new = list((Counter(after) - before).elements())
        if new:
            for message in new:
                form.add_error(None, message)
            return self.form_invalid(form)

        TimetableEntry.objects.update_or_create(
            session=session,
            defaults={
                "timetable": timetable,
                "room": room,
                "slot": slot,
                "locked": True,
            },
        )
        flash(
            self.request,
            str(
                _(
                    "Η συνεδρία «%(session)s» τοποθετήθηκε και κλειδώθηκε: %(slot)s, %(room)s."
                )
                % {
                    "session": session,
                    "slot": "{} {}".format(
                        slot.get_day_display(), slot.start_time.strftime("%H:%M")
                    ),
                    "room": room.name,
                }
            ),
        )
        return redirect("timetabling:entry_list", pk=timetable.pk)
