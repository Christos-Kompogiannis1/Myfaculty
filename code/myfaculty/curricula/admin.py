from django.contrib import admin

from .models import (
    Course,
    Department,
    Director,
    Institution,
    LabCourse,
    School,
    StudyProgram,
)


class LabCourseInline(admin.TabularInline):
    model = LabCourse
    extra = 0
    filter_horizontal = ("assigned_to",)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    inlines = [LabCourseInline]


admin.site.register(School)
admin.site.register(Department)
admin.site.register(StudyProgram)
admin.site.register(Director)
admin.site.register(Institution)
