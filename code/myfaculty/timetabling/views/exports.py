from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import Http404, HttpResponse
from django.utils.translation import gettext as _
from django.views.generic import View
from export.utils import render_html_to_pdf, sanitize_excel_string

from ..models import CourseSession, Timetable
from .common import SecretariatMixin, TeacherMixin
from .schedule import (
    SCHEDULE_MODES,
    build_grid,
    entries_queryset,
    secretariat_selection,
)

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def no_formulas(ws):
    """Ό,τι κείμενο ξεκινά με «=» να μένει κείμενο και να μην εκτελείται ως τύπος στο Excel."""
    for row in ws.iter_rows():
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"


def list_rows(timetable, entries):
    """Γραμμές λίστας (ταξινομημένες ανά ημέρα/ώρα) για το export."""
    slots = list(timetable.slots.all())
    position = {s.pk: i for i, s in enumerate(slots)}
    rows = []
    for e in entries:
        session = e.session
        last = slots[position[e.slot_id] + session.n_slots - 1]
        kind = session.kind_label()
        if session.kind == CourseSession.LAB:
            kind += f" {session.group_text()}"
        rows.append(
            (
                (e.slot.day, e.slot.start_time),
                [
                    str(e.slot.get_day_display()),
                    f"{e.slot.start_time:%H:%M}–{last.end_time:%H:%M}",
                    e.room.name,
                    session.program_title(),
                    session.semester_text(),
                    session.course_label(),
                    kind,
                    session.instructors_text(),
                ],
            )
        )
    rows.sort(key=lambda r: r[0])
    return [r[1] for r in rows]


def export_workbook(timetable, entries, title):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="BBBBBB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")
    bold = Font(bold=True)

    wb = Workbook()
    ws = wb.active
    ws.title = _("Πλέγμα")
    ws["A1"] = sanitize_excel_string(f"{timetable.label()} · {title}")
    ws["A1"].font = Font(bold=True, size=13)
    grid = build_grid(timetable, entries)
    ws.append([])
    ws.append([""] + [str(d) for d in grid["days"]])
    for cell in ws[3]:
        cell.font = bold
        cell.alignment = Alignment(horizontal="center")
        cell.border = border
    for row in grid["rows"]:
        values = [row["label"]]
        for c in row["cells"]:
            parts = []
            for it in c["items"]:
                if it["first"]:
                    parts.append(
                        f"{it['title']}\n{it['kind']} · {it['room']}\n{it['teachers']}"
                    )
                else:
                    parts.append(f"↳ {it['title']}")
            values.append(sanitize_excel_string("\n\n".join(parts)) if parts else "")
        ws.append(values)
        r = ws.max_row
        ws.cell(r, 1).font = bold
        ws.cell(r, 1).border = border
        for j, c in enumerate(row["cells"], start=2):
            cell = ws.cell(r, j)
            cell.alignment = wrap
            cell.border = border
            if c["items"]:
                cell.fill = PatternFill(
                    "solid", fgColor=c["items"][0]["color"].lstrip("#")
                )
            elif c["blocked"]:
                cell.fill = PatternFill("solid", fgColor="DDDDDD")
        ws.row_dimensions[r].height = 75
    ws.column_dimensions["A"].width = 14
    for j in range(2, len(grid["days"]) + 2):
        ws.column_dimensions[get_column_letter(j)].width = 34

    ws2 = wb.create_sheet(_("Λίστα"))
    ws2.append(
        [
            _("Ημέρα"),
            _("Ώρα"),
            _("Αίθουσα"),
            _("Πρόγραμμα"),
            _("Εξάμηνο"),
            _("Μάθημα"),
            _("Είδος"),
            _("Διδάσκοντες"),
        ]
    )
    for cell in ws2[1]:
        cell.font = bold
    for row in list_rows(timetable, entries):
        ws2.append([sanitize_excel_string(v) for v in row])
    for j, width in enumerate([12, 14, 12, 28, 9, 44, 16, 36], start=1):
        ws2.column_dimensions[get_column_letter(j)].width = width
    ws2.freeze_panes = "A2"
    no_formulas(ws)
    no_formulas(ws2)
    return wb


def workbook_response(wb, filename):
    response = HttpResponse(content_type=XLSX_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


class ScheduleExport(LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        timetable, mode, options, selected, entries = secretariat_selection(request, pk)
        title = f"{dict(SCHEDULE_MODES)[mode]}: {dict(options).get(selected, '')}"
        return workbook_response(
            export_workbook(timetable, entries, title),
            f"schedule_{timetable.pk}_{mode}.xlsx",
        )


class MyScheduleExport(LoginRequiredMixin, TeacherMixin, UserPassesTestMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        staff = self.staff()
        timetable = (
            Timetable.objects.filter(
                pk=pk, status=Timetable.PUBLISHED, sessions__instructors=staff
            )
            .distinct()
            .first()
        )
        if timetable is None:
            raise Http404
        entries = list(entries_queryset(timetable).filter(session__instructors=staff))
        return workbook_response(
            export_workbook(timetable, entries, _("Το πρόγραμμα διδασκαλίας μου")),
            f"my_schedule_{timetable.pk}.xlsx",
        )


def pdf_response(timetable, grid, title, filename):
    pdf = render_html_to_pdf(
        "timetabling/schedule_pdf.html",
        {"timetable": timetable, "grid": grid, "title": title},
    )
    response = HttpResponse(pdf.read(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class SchedulePdf(LoginRequiredMixin, SecretariatMixin, UserPassesTestMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        timetable, mode, options, selected, entries = secretariat_selection(request, pk)
        title = f"{dict(SCHEDULE_MODES)[mode]}: {dict(options).get(selected, '')}"
        return pdf_response(
            timetable,
            build_grid(timetable, entries),
            title,
            f"schedule_{timetable.pk}_{mode}.pdf",
        )


class MySchedulePdf(LoginRequiredMixin, TeacherMixin, UserPassesTestMixin, View):
    http_method_names = ["get"]

    def get(self, request, pk):
        staff = self.staff()
        timetable = (
            Timetable.objects.filter(
                pk=pk, status=Timetable.PUBLISHED, sessions__instructors=staff
            )
            .distinct()
            .first()
        )
        if timetable is None:
            raise Http404
        entries = list(entries_queryset(timetable).filter(session__instructors=staff))
        return pdf_response(
            timetable,
            build_grid(timetable, entries),
            _("Το πρόγραμμα διδασκαλίας μου"),
            f"my_schedule_{timetable.pk}.pdf",
        )
