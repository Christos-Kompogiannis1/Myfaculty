"""Δημιουργεί ό,τι χρειάζεται για δοκιμή του ωρολογίου πάνω στα μαθήματα και τους διδάσκοντες
που φορτώνει το initial_data (αίθουσες, ωρολόγια, slots, φοιτητές ανά εξάμηνο, συνεδρίες,
δηλώσεις διαθεσιμότητας). Τρέξε πρώτα το initial_data.

    python manage.py seed_timetabling
    python manage.py seed_timetabling --solve --time-limit 120
    python manage.py seed_timetabling --reset --seed 7 --availability 0.7

Το --reset σβήνει τα ωρολόγια του έτους (και ό,τι κρέμεται από αυτά) και τις αίθουσες του seeder.
Μαθήματα, διδάσκοντες και προγράμματα δεν πειράζονται ποτέ.
"""

import datetime
import random

from curricula.models import Course, Department, StudyProgram
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from timetabling.models import (
    CohortSize,
    CourseSession,
    ProgramTimeWindow,
    Room,
    SlotAvailability,
    Timetable,
)

# Φοιτητές ανά εξάμηνο, ανά short_en προγράμματος (θόρυβος -8%..0, ποτέ πάνω από το όριο).
# Μεγαλύτερη αίθουσα: 120 θέσεις· οι υπόλοιπες 40. Γι' αυτό τα εξάμηνα 4+ είναι ≤ 40 και τα
# εργαστήρια (40 θέσεις) σπάνε σε ceil(φοιτητές/40) τμήματα. Συμφωνεί με το initial_data.
COHORTS = {
    "und": {1: 120, 2: 100, 3: 90, 4: 40, 5: 40, 6: 40, 7: 40, 8: 40},
    "csi": {1: 20, 2: 18},
    "csi_cloud": {1: 20, 2: 18},
    "csi_mgmt": {1: 20, 2: 18},
    "applied": {1: 35, 2: 32, 3: 30},
}
DEFAULT_COHORT = 40
EVENING_PROGRAMS = {
    "csi",
    "csi_cloud",
    "csi_mgmt",
    "applied",
}  # μεταπτυχιακά: 17:00-21:00
EVENING = (datetime.time(17, 0), datetime.time(21, 0))

# (όνομα, χωρητικότητα, εργαστήριο) — ίδιες με το initial_data
ROOMS = [
    ("Αίθουσα 1", 120, False),
    ("Αίθουσα 2", 40, False),
    ("Αίθουσα 3", 40, False),
    ("Αίθουσα 4", 40, False),
    ("Εργαστήριο 1", 40, True),
    ("Εργαστήριο 2", 40, True),
]


class Command(BaseCommand):
    help = "Αίθουσες, ωρολόγια, φοιτητές και διαθεσιμότητες για δοκιμή του ωρολογίου."

    def add_arguments(self, parser):
        parser.add_argument(
            "--department", help="short_en τμήματος (προεπιλογή dit)", default="dit"
        )
        parser.add_argument(
            "--year", type=int, default=2026, help="έτος έναρξης (προεπιλογή 2026)"
        )
        parser.add_argument("--period", choices=["W", "S", "both"], default="both")
        parser.add_argument("--slot-minutes", type=int, default=60)
        parser.add_argument("--day-start", default="09:00")
        parser.add_argument("--day-end", default="21:00")
        parser.add_argument(
            "--days", type=int, default=5, help="ημέρες/εβδομάδα (προεπιλογή 5)"
        )
        parser.add_argument(
            "--availability",
            type=float,
            default=0.8,
            help="πιθανότητα να είναι διαθέσιμος ένας διδάσκων σε ένα slot",
        )
        parser.add_argument("--no-availability", action="store_true")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--reset", action="store_true")
        parser.add_argument(
            "--solve", action="store_true", help="τρέξε τον solver στο τέλος"
        )
        parser.add_argument("--time-limit", type=int, default=60)

    @transaction.atomic
    def handle(self, *args, **o):
        self.rng = random.Random(o["seed"])
        self.o = o
        try:
            self.dep = Department.objects.get(short_en=o["department"])
        except Department.DoesNotExist:
            raise CommandError("Δεν βρέθηκε το τμήμα. Έτρεξες πρώτα το initial_data;")
        self.programs = list(
            StudyProgram.objects.filter(
                pk__in=Course.objects.filter(program__department=self.dep).values(
                    "program"
                )
            )
        )
        if not self.programs:
            raise CommandError(
                "Κανένα πρόγραμμα με μαθήματα. Έτρεξες πρώτα το initial_data;"
            )
        if o["reset"]:
            self.reset()
        self.make_rooms()
        timetables = self.make_timetables()
        for tt in timetables:
            n = tt.sessions.count()
            labs = tt.sessions.filter(kind=CourseSession.LAB).count()
            need = sum(s.n_slots for s in tt.sessions.all())
            self.stdout.write(
                f"{tt}: {n} συνεδρίες ({labs} εργαστηρίου), {need} slots προς τοποθέτηση σε {tt.slots.count()}"
            )
        self.stdout.write(self.style.SUCCESS("Ο seeder τελείωσε."))
        if o["solve"]:
            transaction.on_commit(lambda: self.solve(timetables))

    def reset(self):
        Timetable.objects.filter(
            department=self.dep, start_year=self.o["year"]
        ).delete()
        Room.objects.filter(
            department=self.dep, name__in=[r[0] for r in ROOMS]
        ).delete()
        self.stdout.write(
            "Reset: διαγράφηκαν τα ωρολόγια του έτους και οι αίθουσες του seeder."
        )

    def make_rooms(self):
        for name, cap, lab in ROOMS:
            Room.objects.update_or_create(
                department=self.dep,
                name=name,
                defaults={"capacity": cap, "is_lab": lab, "active": True},
            )
        self.stdout.write(f"Αίθουσες: {len(ROOMS)}")

    def make_timetables(self):
        periods = ["W", "S"] if self.o["period"] == "both" else [self.o["period"]]
        start = datetime.time.fromisoformat(self.o["day_start"])
        end = datetime.time.fromisoformat(self.o["day_end"])
        days = list(range(self.o["days"]))
        out = []
        for period in periods:
            tt, _ = Timetable.objects.get_or_create(
                department=self.dep,
                start_year=self.o["year"],
                period=period,
                defaults={"slot_minutes": self.o["slot_minutes"]},
            )
            tt.generate_slots(days, start, end)
            self.make_windows(tt, days)
            self.make_cohorts(tt)
            report = tt.sync_sessions()
            for problem in report["problems"]:
                self.stdout.write(self.style.WARNING(f"  ! {problem}"))
            if not self.o["no_availability"]:
                self.make_availability(tt)
            out.append(tt)
        return out

    def make_windows(self, tt, days):
        for prog in self.programs:
            if prog.short_en not in EVENING_PROGRAMS:
                continue
            for day in days:
                try:
                    ProgramTimeWindow.objects.get_or_create(
                        timetable=tt,
                        program=prog,
                        day=day,
                        defaults={"start_time": EVENING[0], "end_time": EVENING[1]},
                    )
                except Exception as exc:  # άγνωστα υποχρεωτικά πεδία
                    self.stdout.write(
                        self.style.WARNING(f"  ! παράθυρο ωραρίου: {exc}")
                    )
                    return

    def make_cohorts(self, tt):
        for program, semester in tt.cohort_rows():
            base = COHORTS.get(program.short_en, {}).get(semester, DEFAULT_COHORT)
            students = max(8, min(base, round(base * self.rng.uniform(0.92, 1.0))))
            CohortSize.objects.update_or_create(
                timetable=tt,
                program=program,
                semester=semester,
                defaults={"students": students},
            )

    def make_availability(self, tt):
        tt.open_declarations()
        by_day = {}
        for s in tt.slots.filter(blocked=False):
            by_day.setdefault(s.day, []).append(s)
        p = self.o["availability"]
        total = 0
        for sub in tt.submissions.select_related("staffmember"):
            SlotAvailability.objects.filter(
                staffmember=sub.staffmember, slot__timetable=tt
            ).delete()
            # όσοι διδάσκουν σε βραδινό πρόγραμμα (μεταπτυχιακά): σχεδόν πάντα διαθέσιμοι και χωρίς
            # ελεύθερη ημέρα, αλλιώς τα 3ωρα μαθήματα του βραδινού παραθύρου δεν βρίσκουν διάστημα
            evening = any(
                c.program.short_en in EVENING_PROGRAMS
                for c in tt.courses_for(sub.staffmember)
            )
            p_t = max(p, 0.95) if evening else p
            free_day = (
                self.rng.choice(list(by_day))
                if not evening and self.rng.random() < 0.5
                else None
            )
            rows = [
                SlotAvailability(
                    slot=slot,
                    staffmember=sub.staffmember,
                    preferred=self.rng.random() < 0.3,
                )
                for day, day_slots in by_day.items()
                if day != free_day
                for slot in day_slots
                if self.rng.random() < p_t
            ]
            SlotAvailability.objects.bulk_create(rows)
            total += len(rows)
            sub.mark_submitted()
        self.stdout.write(
            f"{tt}: δηλώσεις {tt.submissions.count()} διδασκόντων, {total} slots"
        )

    def solve(self, timetables):
        from timetabling.tasks import solve_timetable

        for tt in timetables:
            self.stdout.write(f"Solver για {tt} (όριο {self.o['time_limit']}s)...")
            solve_timetable(tt.pk, self.o["time_limit"])
            tt.refresh_from_db()
            self.stdout.write(
                f"  -> {tt.solve_status} | στόχος {tt.solve_objective} | {tt.solve_message[:300]}"
            )
