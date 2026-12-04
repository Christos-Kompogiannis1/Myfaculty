from django.utils import timezone
from django.utils.html import escape
from mailer.gmail import notify

from .models import TeacherSubmission, TimetableEntry


def name_of(staff):
    return escape(staff.display_name or str(staff))


def send_declaration_emails(timetable, url, reminder=False):
    """Άνοιγμα συλλογής δηλώσεων (reminder=False) ή υπενθύμιση σε όσους δεν έχουν υποβάλει.
    Επιστρέφει (στάλθηκαν, χωρίς_email)."""
    submissions = timetable.submissions.select_related("staffmember")
    if reminder:
        submissions = submissions.exclude(status=TeacherSubmission.SUBMITTED)
    subject = (
        "Υπενθύμιση: δήλωση διαθεσιμότητας"
        if reminder
        else "Δήλωση διαθεσιμότητας διδασκαλίας"
    )
    sent = skipped = 0
    for sub in submissions:
        email = sub.staffmember.email
        if not email:
            skipped += 1
            continue
        body = (
            f"<p>Αγαπητέ/ή {name_of(sub.staffmember)},</p>"
            f"<p>{'Υπενθυμίζουμε ότι δεν έχετε υποβάλει' if reminder else 'Άνοιξε η'} "
            f"δήλωση διαθεσιμότητας διδασκαλίας για το ωρολόγιο πρόγραμμα "
            f"<b>{escape(timetable.label())}</b> ({escape(str(timetable.department))}).</p>"
            f"<p>Προθεσμία: <b>{escape(timetable.deadline_text())}</b></p>"
            f'<p><a href="{url}">Δήλωση διαθεσιμότητας</a></p>'
        )
        notify.delay(email, subject, body)
        sent += 1
        sub.notified_at = timezone.now()
        fields = ["notified_at"]
        if sub.status == TeacherSubmission.PENDING:
            sub.status = TeacherSubmission.NOTIFIED
            fields.append("status")
        sub.save(update_fields=fields)
    return sent, skipped


def send_publication_emails(timetable, url):
    """Στέλνει σε κάθε διδάσκοντα τις δικές του συνεδρίες. Επιστρέφει (στάλθηκαν, χωρίς_email)."""
    slots = list(timetable.slots.all())
    position = {s.pk: i for i, s in enumerate(slots)}
    per_teacher = {}
    entries = (
        TimetableEntry.objects.filter(timetable=timetable)
        .select_related("session", "session__course", "room", "slot")
        .prefetch_related("session__instructors")
    )
    for e in entries:
        session = e.session
        last = slots[position[e.slot_id] + session.n_slots - 1]
        kind = session.kind_label()
        if session.group_text() != "—":
            kind += f" {session.group_text()}"
        line = (
            f"{e.slot.get_day_display()} {e.slot.start_time:%H:%M}–{last.end_time:%H:%M} · "
            f"{escape(session.course_label())} ({escape(kind)}) · {escape(e.room.name)}"
        )
        for teacher in session.instructors.all():
            per_teacher.setdefault(teacher, []).append(
                (e.slot.day, e.slot.start_time, line)
            )
    sent = skipped = 0
    for teacher, rows in per_teacher.items():
        if not teacher.email:
            skipped += 1
            continue
        items = "".join(
            f"<li>{line}</li>" for _, _, line in sorted(rows, key=lambda r: r[:2])
        )
        body = (
            f"<p>Αγαπητέ/ή {name_of(teacher)},</p>"
            f"<p>Δημοσιεύθηκε το ωρολόγιο πρόγραμμα <b>{escape(timetable.label())}</b>. "
            f"Οι συνεδρίες σας:</p><ul>{items}</ul>"
            f'<p><a href="{url}">Το πρόγραμμά μου</a></p>'
        )
        notify.delay(teacher.email, "Δημοσίευση ωρολογίου προγράμματος", body)
        sent += 1
    return sent, skipped
