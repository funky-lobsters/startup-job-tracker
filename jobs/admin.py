from django.contrib import admin

from .models import Company, Job, ScoutLead


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "stage", "location", "careers_url", "discovered_via", "yc_batch", "jobs_refreshed_at")
    list_filter = ("stage", "industry", "discovered_via")
    search_fields = ("name",)
    readonly_fields = ("brand_tint_tried_at",)  # set by pick_brand_tints (issue #69)


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "role_type", "location", "posted_date", "source", "is_open")
    list_filter = ("is_open", "source", "role_type", "company__stage")
    search_fields = ("title", "company__name")


@admin.register(ScoutLead)
class ScoutLeadAdmin(admin.ModelAdmin):
    """What the scout found and why each startup was or wasn't added (issue #108)."""
    list_display = ("name", "domain", "found_via", "status", "reason", "checked_at")
    list_filter = ("status", "found_via")
    search_fields = ("name", "domain", "reason")
    readonly_fields = ("found_at",)
