import datetime

from core.models import TrackedModel
from curricula.models import Course, Department, StudyProgram
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from myprofile.models import StaffMember
from scopes.models import ScopedModelPrg, ScopedQueryPrg

from .availability import SlotAvailability, TeacherSubmission
from .base import DAY_CHOICES, DepartmentScopedModel, DepartmentScopedQuery
from .rooms import Room
from .sessions import CourseSession


class TimetableScopedQuery(ScopedQueryPrg):
    def scope_filter(self, scope):
        return self.filter(
            Q(timetable__department__in=scope["departments"])
            | Q(timetable__department__in=scope["programs"].values("department"))
        )


class Timetable(DepartmentScopedModel):
    """Ωρολόγιο πρόγραμμα ενός ακαδημαϊκού έτους και περιόδου. Κρατάει το ωράριο (slots),
    τους κανόνες, τις δηλώσεις των διδασκόντων, τις συνεδρίες και (αργότερα) το αποτέλεσμα του solver."""

    WINTER = "W"
    SPRING = "S"
    PERIOD_CHOICES = [(WINTER, _("Χειμερινό")), (SPRING, _("Εαρινό"))]

    DRAFT = "draft"
    COLLECTING = "collecting"
    REVIEW = "review"
    PUBLISHED = "published"
    STATUS_CHOICES = [
        (DRAFT, _("Πρόχειρο")),
        (COLLECTING, _("Συλλογή δηλώσεων")),
        (REVIEW, _("Προς έλεγχο")),
        (PUBLISHED, _("Δημοσιευμένο")),
    ]

    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="timetables"
    )
    start_year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(2000), MaxValueValidator(2100)]
    )
    period = models.CharField(max_length=1, choices=PERIOD_CHOICES)
    slot_minutes = models.PositiveSmallIntegerField(
        default=60, validators=[MinValueValidator(15), MaxValueValidator(240)]
    )
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=DRAFT)
    deadline = models.DateField(null=True, blank=True)
    solve_status = models.CharField(max_length=20, blank=True, default="")
    solve_message = models.TextField(blank=True, default="")
    solve_objective = models.FloatField(null=True, blank=True)
    solved_at = models.DateTimeField(null=True, blank=True)
    solve_running = models.BooleanField(default=False)
    objects = DepartmentScopedQuery.as_manager()

    class Meta:
        ordering = ["-start_year", "period"]
        unique_together = ("department", "start_year", "period")

    @staticmethod
    def period_for_semester(semester):
        """Μονά εξάμηνα σπουδών -> χειμερινό, ζυγά -> εαρινό."""
        return Timetable.WINTER if int(semester) % 2 else Timetable.SPRING

    def label(self):
        return f"{self.start_year}-{(self.start_year + 1) % 100:02d} {self.get_period_display()}"

    def status_label(self):
        return self.get_status_display()

    def deadline_text(self):
        return self.deadline.strftime("%d/%m/%Y") if self.deadline else "—"

    def slot_count(self):
        return self.slots.count()

    def slots_locked(self):
        """Τα slots δεν δημιουργούνται/διαγράφονται όταν υπάρχουν ή μαζεύονται δηλώσεις."""
        return (
            self.status != self.DRAFT
            or SlotAvailability.objects.filter(slot__timetable=self).exists()
        )

    def sessions_editable(self):
        return self.status != self.PUBLISHED

    def generate_slots(self, days, start, end):
        """Δημιουργεί slots για τις ημέρες `days` από `start` έως `end`.
        Δεν πειράζει όσα υπάρχουν ήδη. Επιστρέφει πόσα δημιουργήθηκαν."""
        step = self.slot_minutes
        start_min = start.hour * 60 + start.minute
        end_min = end.hour * 60 + end.minute
        existing = set(self.slots.values_list("day", "start_time"))
        new = []
        for day in days:
            t = start_min
            while t + step <= end_min:
                begin = datetime.time(t // 60, t % 60)
                if (day, begin) not in existing:
                    finish = datetime.time((t + step) // 60, (t + step) % 60)
                    new.append(
                        TimeSlot(
                            timetable=self, day=day, start_time=begin, end_time=finish
                        )
                    )
                t += step
        TimeSlot.objects.bulk_create(new)
        return len(new)

    def copy_from(self, other):
        """Αντιγράφει slots (και τα μπλοκαρισμένα) και κανόνες από άλλο ωρολόγιο."""
        TimeSlot.objects.bulk_create(
            [
                TimeSlot(
                    timetable=self,
                    day=s.day,
                    start_time=s.start_time,
                    end_time=s.end_time,
                    blocked=s.blocked,
                )
                for s in other.slots.all()
            ]
        )
        ProgramTimeWindow.objects.bulk_create(
            [
                ProgramTimeWindow(
                    timetable=self,
                    program_type=w.program_type,
                    program=w.program,
                    day=w.day,
                    start_time=w.start_time,
                    end_time=w.end_time,
                )
                for w in other.windows.all()
            ]
        )

    # ----- Μαθήματα και διδάσκοντες της περιόδου -----

    def period_courses(self, programs=None):
        """Ενεργά μαθήματα του τμήματος που διδάσκονται στην περίοδο (μονά εξάμηνα σπουδών
        στο χειμερινό, ζυγά στο εαρινό). Δεν περιλαμβάνονται διδακτορικά/μεταδιδακτορικά."""
        courses = (
            Course.objects.filter(active=True, program__department=self.department)
            .exclude(program__active=False)
            .exclude(program__type__in=[StudyProgram.DOCTORAL, StudyProgram.POSTDOC])
            .select_related("program")
            .prefetch_related("assigned_to", "lab_courses__assigned_to")
            .order_by("program_id", "semester", "code_gr")
        )
        if programs is not None:
            courses = courses.filter(program__in=programs)
        return [
            c
            for c in courses
            if c.semester is not None
            and self.period == self.period_for_semester(c.semester)
        ]

    @staticmethod
    def course_teachers(course):
        """Όλοι οι διδάσκοντες ενός μαθήματος: θεωρίας και τμημάτων εργαστηρίου."""
        teachers = list(course.assigned_to.all())
        for lab in course.lab_courses.all():
            teachers.extend(lab.assigned_to.all())
        return teachers

    @staticmethod
    def allowed_instructors(courses):
        """{(course_id, kind, group_no): [staff_id]}: η θεωρία παίρνει τους διδάσκοντες του μαθήματος,
        κάθε τμήμα εργαστηρίου τους δικούς του (αν δεν έχει, του μαθήματος)."""
        out = {}
        for course in courses:
            theory = [s.pk for s in course.assigned_to.all()]
            out[(course.pk, CourseSession.THEORY, 0)] = theory
            for lab in course.lab_courses.all():
                own = [s.pk for s in lab.assigned_to.all()]
                out[(course.pk, CourseSession.LAB, lab.number)] = own or theory
        return out

    def courses_for(self, staffmember):
        """Μαθήματα της περιόδου που διδάσκει ο διδάσκων."""
        return [
            c
            for c in self.period_courses()
            if any(s.pk == staffmember.pk for s in self.course_teachers(c))
        ]

    def programs_for(self, staffmember):
        """Τα προγράμματα σπουδών των μαθημάτων που διδάσκει ο διδάσκων στην περίοδο."""
        found = {}
        for course in self.courses_for(staffmember):
            found[course.program_id] = course.program
        return sorted(found.values(), key=lambda p: p.pk)

    def eligible_teachers(self):
        """Εσωτερικοί διδάσκοντες που εμφανίζονται στο assigned_to μαθημάτων της περιόδου."""
        ids = set()
        for course in self.period_courses():
            ids.update(s.pk for s in self.course_teachers(course))
        return StaffMember.objects.filter(id__in=ids, is_internal=True)

    def open_declarations(self):
        existing = set(self.submissions.values_list("staffmember_id", flat=True))
        TeacherSubmission.objects.bulk_create(
            [
                TeacherSubmission(timetable=self, staffmember=s)
                for s in self.eligible_teachers()
                if s.pk not in existing
            ]
        )
        self.status = self.COLLECTING
        self.save(update_fields=["status"])

    def close_declarations(self):
        self.status = self.DRAFT
        self.save(update_fields=["status"])

    # ----- Συνεδρίες μαθημάτων -----

    def slots_for_hours(self, hours):
        """Αριθμός slots για τις ώρες διδασκαλίας, ή None αν δεν βγαίνει ακέραιος."""
        minutes = hours * 60
        n = round(minutes / self.slot_minutes)
        if n >= 1 and abs(n * self.slot_minutes - minutes) < 0.01:
            return n
        return None

    def required_sessions(self, programs=None):
        """Από τα μαθήματα της περιόδου: ({(course_id, kind, group_no): n_slots}, προβλήματα)."""
        required, problems, reported = {}, [], set()
        for course in self.period_courses(programs):
            specs = []
            if course.weekly_hours:
                specs.append((CourseSession.THEORY, 0, course.weekly_hours))
            if course.weekly_lab_hours:
                labs = list(course.lab_courses.all())
                if not labs:
                    problems.append(
                        _(
                            "%(course)s: έχει ώρες εργαστηρίου αλλά κανένα τμήμα εργαστηρίου."
                        )
                        % {"course": f"{course.code_gr} {course.title_gr}"}
                    )
                specs.extend(
                    (CourseSession.LAB, lab.number, course.weekly_lab_hours)
                    for lab in labs
                )
            for kind, group, hours in specs:
                n = self.slots_for_hours(hours)
                if n is None:
                    if (course.pk, kind) not in reported:
                        reported.add((course.pk, kind))
                        problems.append(
                            _(
                                "%(course)s: οι %(hours)s ώρες δεν είναι ακέραιο πολλαπλάσιο του slot (%(minutes)s′)."
                            )
                            % {
                                "course": f"{course.code_gr} {course.title_gr}",
                                "hours": f"{hours:g}",
                                "minutes": self.slot_minutes,
                            }
                        )
                    continue
                required[(course.pk, kind, group)] = n
        return required, problems

    def _previous_instructors(self):
        """Διδάσκοντες των Διαλέξεων άλλων ωρολογίων του τμήματος (η πιο πρόσφατη κερδίζει)."""
        others = (
            CourseSession.objects.filter(timetable__department=self.department)
            .exclude(timetable=self)
            .select_related("timetable")
            .prefetch_related("instructors")
            .order_by("-timetable__start_year", "timetable__period")
        )
        previous = {}
        for session in others:
            previous.setdefault(
                (session.course_id, session.kind, session.group_no),
                [i.pk for i in session.instructors.all()],
            )
        return previous

    @transaction.atomic
    def sync_sessions(self, programs=None):
        """Φέρνει τις συνεδρίες σε συμφωνία με τα μαθήματα (μόνο για τα `programs`, αν δοθούν).
        Προσθέτει όσες λείπουν, διαγράφει όσες περισσεύουν, ενημερώνει τη διάρκεια και
        δεν αλλάζει τις επιλογές διδασκόντων της γραμματείας."""
        required, problems = self.required_sessions(programs)
        courses = {c.pk: c for c in self.period_courses(programs)}
        existing_qs = self.sessions.all()
        if programs is not None:
            existing_qs = existing_qs.filter(course__program__in=programs)
        existing = {
            (s.course_id, s.kind, s.group_no): s
            for s in existing_qs.prefetch_related("instructors")
        }
        previous = self._previous_instructors()
        allowed = self.allowed_instructors(courses.values())
        stale = [s.pk for key, s in existing.items() if key not in required]
        CourseSession.objects.filter(pk__in=stale).delete()

        created = updated = 0
        for key, n in required.items():
            course = courses[key[0]]
            assigned = allowed.get(key, [])
            session = existing.get(key)
            if session is None:
                session = CourseSession.objects.create(
                    timetable=self,
                    course=course,
                    kind=key[1],
                    group_no=key[2],
                    n_slots=n,
                )
                carried = [pk for pk in previous.get(key, []) if pk in assigned]
                session.instructors.set(carried or assigned)
                created += 1
            else:
                if session.n_slots != n:
                    session.n_slots = n
                    session.save(update_fields=["n_slots"])
                    updated += 1
                gone = [i.pk for i in session.instructors.all() if i.pk not in assigned]
                if gone:
                    session.instructors.remove(*gone)
        return {
            "created": created,
            "updated": updated,
            "deleted": len(stale),
            "problems": problems,
        }

    def session_problems(self, programs=None):
        """Έλεγχοι πριν τον solver: λίστα μηνυμάτων για ό,τι θα εμπόδιζε μια λύση."""
        required, problems = self.required_sessions(programs)

        sessions = self.sessions.select_related("course").prefetch_related(
            "instructors", "course__lab_courses"
        )
        if programs is not None:
            sessions = sessions.filter(course__program__in=programs)
        sessions = list(sessions)

        existing = {(s.course_id, s.kind, s.group_no) for s in sessions}
        missing = len(set(required) - existing)
        extra = len(existing - set(required))
        if missing or extra:
            problems.append(
                _(
                    "Οι διαλέξεις και τα εργαστήρια δεν είναι συγχρονισμένα με τα μαθήματα "
                    "(λείπουν %(missing)s, περισσεύουν %(extra)s). "
                    "Πάτησε «Συγχρονισμός με τα μαθήματα»."
                )
                % {"missing": missing, "extra": extra}
            )

        rooms = list(Room.objects.filter(department=self.department, active=True))
        max_room = max((r.capacity for r in rooms), default=None)
        max_lab = max((r.capacity for r in rooms if r.is_lab), default=None)
        cohorts = {(c.program_id, c.semester): c.students for c in self.cohorts.all()}

        reported = set()
        for s in sessions:
            course = s.course
            label = f"{course.code_gr} {course.title_gr}"
            group = f" {s.group_no}" if s.kind == CourseSession.LAB else ""
            students = cohorts.get((course.program_id, int(course.semester)))
            if not s.instructors.all():
                problems.append(
                    _("%(course)s (%(kind)s%(group)s): δεν έχει διδάσκοντα.")
                    % {"course": label, "kind": s.get_kind_display(), "group": group}
                )

            if not students:
                cohort_key = ("cohort", course.program_id, int(course.semester))
                if cohort_key not in reported:
                    reported.add(cohort_key)
                    problems.append(
                        _(
                            "%(program)s, εξάμηνο %(semester)s: δεν έχουν οριστεί εκτιμώμενοι φοιτητές (βλ. «Φοιτητές ανά εξάμηνο»)."
                        )
                        % {"program": course.program, "semester": int(course.semester)}
                    )
                continue

            key = (course.pk, s.kind)
            if key in reported:
                continue
            reported.add(key)

            if s.kind == CourseSession.LAB:
                need = -(-students // max(len(course.lab_courses.all()), 1))
                limit, what = max_lab, _("εργαστηριακή αίθουσα")
            else:
                need = students
                limit, what = max_room, _("αίθουσα")

            if limit is None:
                if ("rooms", s.kind) not in reported:
                    reported.add(("rooms", s.kind))
                    problems.append(
                        _("Δεν υπάρχει καμία ενεργή %(what)s στο τμήμα.")
                        % {"what": what}
                    )
            elif need > limit:
                problems.append(
                    _(
                        "%(course)s (%(kind)s): χρειάζονται %(need)s θέσεις, αλλά η μεγαλύτερη %(what)s έχει %(limit)s."
                    )
                    % {
                        "course": label,
                        "kind": s.get_kind_display(),
                        "need": need,
                        "what": what,
                        "limit": limit,
                    }
                )
        return problems

    def cohort_rows(self):
        """Τα ζεύγη (πρόγραμμα, εξάμηνο) που έχουν μαθήματα στην περίοδο."""
        found = {}
        for course in self.period_courses():
            found[(course.program_id, int(course.semester))] = course.program
        return [
            (program, semester)
            for (_, semester), program in sorted(
                found.items(), key=lambda kv: (kv[0][0], kv[0][1])
            )
        ]

    def __str__(self):
        return f"{self.label()} · {self.department}"


class TimeSlot(models.Model):
    timetable = models.ForeignKey(
        Timetable, on_delete=models.CASCADE, related_name="slots"
    )
    day = models.PositiveSmallIntegerField(choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    blocked = models.BooleanField(default=False)

    class Meta:
        ordering = ["day", "start_time"]
        unique_together = ("timetable", "day", "start_time")

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError(_("Η λήξη πρέπει να είναι μετά την έναρξη."))

    def label(self):
        return f"{self.start_time:%H:%M}–{self.end_time:%H:%M}"

    def __str__(self):
        return f"{self.get_day_display()} {self.start_time:%H:%M}-{self.end_time:%H:%M}"


class ProgramTimeWindow(ScopedModelPrg, TrackedModel):
    """Πότε επιτρέπεται να γίνονται μαθήματα στο ωρολόγιο: ανά τύπο προγράμματος ή ανά πρόγραμμα."""

    timetable = models.ForeignKey(
        Timetable, on_delete=models.CASCADE, related_name="windows"
    )
    program_type = models.CharField(
        max_length=100, choices=StudyProgram.STUDY_CHOICES, blank=True, default=""
    )
    program = models.ForeignKey(
        StudyProgram,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="time_windows",
    )
    day = models.PositiveSmallIntegerField(choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()

    objects = TimetableScopedQuery.as_manager()

    class Meta:
        ordering = ["program_type", "program", "day", "start_time"]

    def scope_query(self, scope):
        department_id = self.timetable.department_id
        return (
            scope["departments"].filter(id=department_id).exists()
            or scope["programs"].filter(department_id=department_id).exists()
        )

    def clean(self):
        if bool(self.program_type) == bool(self.program_id):
            raise ValidationError(
                _(
                    "Διάλεξε είτε τύπο προγράμματος είτε συγκεκριμένο πρόγραμμα (όχι και τα δύο)."
                )
            )
        if (
            self.program_id
            and self.timetable_id
            and self.program.department_id != self.timetable.department_id
        ):
            raise ValidationError(_("Το πρόγραμμα δεν ανήκει στο τμήμα του ωρολογίου."))
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError(_("Η λήξη πρέπει να είναι μετά την έναρξη."))

    def target(self):
        if self.program_id:
            return str(self.program)
        return f"{_('Τύπος')}: {self.program_type}"

    def day_label(self):
        return self.get_day_display()

    def hours(self):
        return f"{self.start_time:%H:%M}–{self.end_time:%H:%M}"

    @classmethod
    def windows_for(cls, timetable, program):
        """Οι κανόνες που ισχύουν για το πρόγραμμα, ή None (τότε επιτρέπονται όλα τα slots)."""
        own = cls.objects.filter(timetable=timetable, program=program)
        if own.exists():
            return own
        by_type = cls.objects.filter(
            timetable=timetable, program__isnull=True, program_type=program.type
        )
        if by_type.exists():
            return by_type
        return None

    @classmethod
    def allowed_slots(cls, timetable, program):
        """Τα slots όπου επιτρέπεται να τοποθετηθούν μαθήματα του προγράμματος."""
        slots = timetable.slots.filter(blocked=False)
        windows = cls.windows_for(timetable, program)
        if windows is None:
            return slots
        condition = Q()
        for w in windows:
            condition |= Q(
                day=w.day, start_time__gte=w.start_time, end_time__lte=w.end_time
            )
        return slots.filter(condition)

    def __str__(self):
        return f"{self.target()} {self.day_label()} {self.hours()}"


class CohortSize(models.Model):
    """Εκτιμώμενοι φοιτητές ενός προγράμματος και εξαμήνου σε ένα ωρολόγιο."""

    timetable = models.ForeignKey(
        Timetable, on_delete=models.CASCADE, related_name="cohorts"
    )
    program = models.ForeignKey(
        StudyProgram, on_delete=models.CASCADE, related_name="+"
    )
    semester = models.PositiveSmallIntegerField()
    students = models.PositiveIntegerField()

    class Meta:
        unique_together = ("timetable", "program", "semester")
        ordering = ["program_id", "semester"]

    def __str__(self):
        return f"{self.program} {_('εξ.')} {self.semester}: {self.students}"
