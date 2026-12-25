"""Review the evidence without permitting arbitrary edits or reauthorization."""

from typing import Any

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone

from .lifecycle import signal, split
from .models import Checkpoint, Marker, MergeLog, Posting, Source, SyncRun
from .sources import allowed, policy, prune

admin.site.site_header = "寻岗 · 来源审核"


class Review(admin.ModelAdmin):
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def get_readonly_fields(
        self, request: HttpRequest, obj: Any = None
    ) -> tuple[str, ...]:
        return tuple(field.name for field in self.model._meta.fields)


@admin.register(Source)
class Sources(Review):
    list_display = (
        "label",
        "mode",
        "paused",
        "policy_version",
        "expires_at",
        "checked_at",
        "last_error",
    )
    actions = ("pause", "resume", "revoke")

    @admin.action(description="暂停采集", permissions=["change"])
    def pause(self, request: HttpRequest, queryset: QuerySet[Source]) -> None:
        for obj in queryset:
            policy(obj.key, "pause")

    @admin.action(description="恢复未过期来源的采集", permissions=["change"])
    def resume(self, request: HttpRequest, queryset: QuerySet[Source]) -> None:
        for obj in queryset:
            policy(obj.key, "resume")

    @admin.action(description="撤权并清除该源缓存", permissions=["change"])
    def revoke(self, request: HttpRequest, queryset: QuerySet[Source]) -> None:
        for obj in queryset:
            policy(obj.key, "revoked")


@admin.register(Posting)
class Postings(Review):
    list_display = (
        "title",
        "company",
        "source",
        "status",
        "misses",
        "job_id",
        "checked_at",
        "valid_until",
    )
    search_fields = ("title", "company", "external_id")
    list_filter = ("source", "status", "separate")
    actions = ("detach", "quarantine")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Posting]:
        prune()
        permitted = [
            s.key
            for s in Source.objects.all()
            if allowed(s, "read") and s.mode == "store"
        ]
        return (
            super()
            .get_queryset(request)
            .filter(source_id__in=permitted, valid_until__gt=timezone.now())
        )

    @admin.action(description="撤销合并，独立保留所选来源记录", permissions=["change"])
    def detach(self, request: HttpRequest, queryset: QuerySet[Posting]) -> None:
        for obj in queryset:
            split(obj)

    @admin.action(description="隔离待核查，暂时隐藏", permissions=["change"])
    def quarantine(self, request: HttpRequest, queryset: QuerySet[Posting]) -> None:
        for obj in queryset:
            signal(obj, "404")


@admin.register(SyncRun)
class Runs(Review):
    list_display = (
        "id",
        "source",
        "scope",
        "version",
        "generation",
        "state",
        "complete",
        "pages",
        "count",
        "error",
        "finished",
    )
    list_filter = ("source", "state", "complete")


@admin.register(MergeLog)
class Logs(Review):
    list_display = ("posting_id", "previous", "target", "reason", "created")


@admin.register(Checkpoint)
class Progress(Review):
    list_display = (
        "source",
        "scope",
        "authoritative",
        "generation",
        "lease_until",
        "latest",
    )


@admin.register(Marker)
class Feedback(Review):
    list_display = ("posting_id", "kind", "created")
    list_filter = ("kind",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Marker]:
        prune()
        return super().get_queryset(request).exclude(kind="favorite")
