from curricula.models import Course
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _
from myprofile.models import StaffMember
from scopes.models import ScopedModelPrg, ScopedQueryPrg


class SessionScopedQuery(ScopedQueryPrg):
    def scope_filter(self, scope):
        return self.filter(course__program__in=scope["programs"])


class CourseSession(ScopedModelPrg):
    """Μία συνεδρία προς τοποθέτηση στην εβδομάδα: η θεωρία ενός μαθήματος ή μία εργαστηριακή ομάδα.
    Παράγεται αυτόματα από τα μαθήματα (Timetable.sync_sessions)."""

    THEORY = "T"
    LAB = "L"
    KIND_CHOICES = [(THEORY, _("Θεωρία")), (LAB, _("Εργαστήριο"))]

    timetable = models.ForeignKey(
        "Timetable", on_delete=models.CASCADE, related_name="sessions"
    )
    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, related_name="timetable_sessions"
    )
    kind = models.CharField(max_length=1, choices=KIND_CHOICES)
    group_no = models.PositiveSmallIntegerField(
        default=0
    )  # 0 για θεωρία, 1..N για εργαστήριο
    n_slots = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    instructors = models.ManyToManyField(
        StaffMember, blank=True, related_name="course_sessions"
    )

    objects = SessionScopedQuery.as_manager()

    class Meta:
        ordering = [
            "course__program_id",
            "course__semester",
            "course__code_gr",
            "kind",
            "group_no",
        ]
        unique_together = ("timetable", "course", "kind", "group_no")

    def scope_query(self, scope):
        return scope["programs"].filter(id=self.course.program_id).exists()

    def course_label(self):
        return f"{self.course.code_gr} {self.course.title_gr}"

    def program_title(self):
        return str(self.course.program)

    def semester_text(self):
        return f"{self.course.semester:g}"

    def kind_label(self):
        return self.get_kind_display()

    def group_text(self):
        return str(self.group_no) if self.kind == self.LAB else "—"

    def duration_text(self):
        return f"{self.n_slots * self.timetable.slot_minutes / 60:g}"

    def instructors_text(self):
        people = sorted(self.instructors.all(), key=lambda s: (s.surname, s.given_name))
        return ", ".join(p.display_name or str(p) for p in people) or "—"

    def __str__(self):
        return f"{self.course_label()} · {self.kind_label()} {self.group_text()}"


class TimetableEntry(models.Model):
    """Αποτέλεσμα του solver: πού και πότε γίνεται μια συνεδρία (slot έναρξης + αίθουσα)."""

    timetable = models.ForeignKey(
        "Timetable", on_delete=models.CASCADE, related_name="entries"
    )
    session = models.OneToOneField(
        "CourseSession", on_delete=models.CASCADE, related_name="entry"
    )
    room = models.ForeignKey("Room", on_delete=models.PROTECT, related_name="entries")
    slot = models.ForeignKey(
        "TimeSlot", on_delete=models.CASCADE, related_name="entries"
    )
    locked = models.BooleanField(default=False)

    class Meta:
        ordering = ["slot__day", "slot__start_time", "room__name"]

    def __str__(self):
        return f"{self.session} @ {self.slot} ({self.room})"
