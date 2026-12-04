from django.utils.translation import gettext_lazy as _
from django.urls import reverse_lazy

APPS = {
    "department_secretariat": [
        {
            "title": _("Διπλωματικές"),
            "url": reverse_lazy("theses:sec_list"),
        },
        {
            "title": _("Timesheets"),
            "url": reverse_lazy("timesheets:sec_list"),
        },
        {
            "title": _("Άδειες"),
            "url": reverse_lazy("leaves:sec_list_leaves"),
        },
        {
            "title": _("Έργα"),
            "url": reverse_lazy("projects:sec_list_projects"),
        },
        {
            "title": _("Μαθήματα"),
            "url": reverse_lazy("curricula:list_courses"),
        },
        {
            "title": _("Συνεργάτες"),
            "url": reverse_lazy("myprofile:list_associates"),
        },
        {
            "title": _("Προσωπικό"),
            "url": reverse_lazy("myprofile:list_staff"),
        },
        {
            "title": _("Προκλήσεις Διδακτορικών"),
            "url": reverse_lazy("phdapplications:sec_dashboard"),
        },
        {
            "title": _("Διδακτορικές Διατριβές"),
            "url": reverse_lazy("phdstuds:sec_list_theses"),
        },
        {
            "title": _("Αίθουσες"),
            "url": reverse_lazy("timetabling:room_list"),
        },
        {
            "title": _("Περίοδοι ωρολογίου"),
            "url": reverse_lazy("timetabling:timetable_list"),
        },
        {
            "title": _("Πίνακας ωρολογίου"),
            "url": reverse_lazy("timetabling:schedule_timetables"),
        },
    ],
    "hr": [
        {
            "title": _("Διαχείριση Προσωπικού"),
            "url": reverse_lazy("hrms:hr"),
        }
    ],
    "employee": [
        {
            "title": _("Στοιχεία Εργαζομένου"),
            "url": reverse_lazy("hrms:employee_dashboard"),
        }
    ],
    "secretariat": [
        {
            "title": _("Διπλωματικές"),
            "url": reverse_lazy("theses:sec_list"),
        },
        {
            "title": _("Μαθήματα"),
            "url": reverse_lazy("curricula:list_courses"),
        },
        {
            "title": _("Διδάσκοντες μαθημάτων"),
            "url": reverse_lazy("timetabling:session_timetables"),
        },
        {
            "title": _("Ωρολόγιο προγράμματος"),
            "url": reverse_lazy("timetabling:schedule_timetables"),
        },
    ],
    "doctoral_secretariat": [
        {
            "title": _("Προκλήσεις Διδακτορικών"),
            "url": reverse_lazy("phdapplications:sec_dashboard"),
        },
        {
            "title": _("Διδακτορικές Διατριβές"),
            "url": reverse_lazy("phdstuds:sec_list_theses"),
        },
    ],
    "internal_staff": [
        {
            "title": _("Timesheets"),
            "url": reverse_lazy("timesheets:staff_list"),
        },
        {
            "title": _("Άδειες"),
            "url": reverse_lazy("leaves:staff_list_leaves"),
        },
        {
            "title": _("Έργα"),
            "url": reverse_lazy("projects:staff_list_projects"),
        },
        {
            "title": _("Συνεργάτες"),
            "url": reverse_lazy("myprofile:staff_list_associates"),
        },
        {
            "title": _("Δήλωση διαθεσιμότητας"),
            "url": reverse_lazy("timetabling:availability_list"),
        },
        {
            "title": _("Το πρόγραμμα διδασκαλίας μου"),
            "url": reverse_lazy("timetabling:my_schedules"),
        },
    ],
    "phdstuds_staff": [
        {
            "title": _("Διδακτορικές Διατριβές"),
            "url": reverse_lazy("phdstuds:staff_list_theses"),
        },
    ],
    "course_instructor": [
        {
            "title": _("Μαθήματα"),
            "url": reverse_lazy("curricula:staff_list_course"),
        }
    ],
    "phdapplications_reviewer": [
        {
            "title": _("Προκλήσεις Διδακτορικών"),
            "url": reverse_lazy("phdapplications:rev_dashboard"),
        },
    ],
    "theses_staff": [
        {
            "title": _("Διπλωματικές Εργασίες"),
            "url": reverse_lazy("theses:staff_list"),
        },
    ],
    "profile_staff": [
        {
            "title": _("Στοιχεία Προφίλ"),
            "url": reverse_lazy("myprofile:staff_profile_update"),
        },
    ],
    "associate": [],
    "doctoral_student": [
        {
            "title": _("Το διδακτορικό μου"),
            "url": reverse_lazy("phdstuds:stud_overview"),
        },
    ],
    "theses_student": [
        {
            "title": _("Η διπλωματική μου"),
            "url": reverse_lazy("theses:student_dashboard"),
        }
    ],
    "phdapplications_apply": [
        {
            "title": _("Αίτηση για Διδακτορικό"),
            "url": reverse_lazy("phdapplications:applicant_dashboard"),
        },
    ],
    "change_password": [
        {
            "title": _("Διαχείριση συνθηματικού"),
            "url": reverse_lazy("myprofile:password_change"),
        }
    ],
}
