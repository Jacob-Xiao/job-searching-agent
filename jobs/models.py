import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Source(models.Model):
    class Mode(models.TextChoices):
        STORE = "store", "允许限时缓存"
        TEMPORARY = "temporary", "仅本次请求"
        REVOKED = "revoked", "禁止使用"

    key = models.SlugField(primary_key=True)
    label = models.CharField(max_length=80)
    reference = models.URLField()
    mode = models.CharField(max_length=12, choices=Mode.choices, default=Mode.REVOKED)
    policy_version = models.PositiveIntegerField(default=1)
    expires_at = models.DateTimeField()
    paused = models.BooleanField(default=False)
    checked_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=40, blank=True)


class Opportunity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.CharField(max_length=64, unique=True, null=True)
    batch = models.PositiveIntegerField(default=1)
    closed = models.BooleanField(default=False)


class Posting(models.Model):
    job = models.ForeignKey(
        Opportunity, on_delete=models.PROTECT, null=True, related_name="members"
    )
    facts = models.JSONField(default=dict)
    content_hash = models.CharField(max_length=64, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True, null=True)
    status = models.CharField(max_length=16, default="open")
    misses = models.PositiveSmallIntegerField(default=0)
    scope = models.CharField(max_length=100, blank=True)
    observed = models.ForeignKey("SyncRun", null=True, on_delete=models.SET_NULL)
    separate = models.BooleanField(default=False)
    deadline = models.DateTimeField(null=True)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(Source, on_delete=models.CASCADE)
    external_id = models.CharField(max_length=96)
    version = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    company = models.CharField(max_length=140)
    city = models.CharField(max_length=50, blank=True)
    remote = models.BooleanField()
    skills = models.JSONField(default=list)
    link = models.URLField(max_length=600, blank=True)
    attribution_url = models.URLField(max_length=600, blank=True)
    checked_at = models.DateTimeField()
    valid_until = models.DateTimeField()

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["source", "external_id"], name="source_posting"
            ),
        )
        indexes = (
            models.Index(fields=["source", "valid_until"], name="current_by_source"),
        )


class SyncRun(models.Model):
    source = models.ForeignKey(Source, on_delete=models.CASCADE)
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True)
    version = models.PositiveIntegerField()
    state = models.CharField(max_length=24, default="pending")
    count = models.PositiveIntegerField(default=0)
    scope = models.CharField(max_length=100, blank=True)
    authoritative = models.BooleanField(default=False)
    generation = models.PositiveIntegerField(default=0)
    quality = models.JSONField(default=dict)
    pages = models.PositiveIntegerField(default=0)
    cursors = models.JSONField(default=list)
    complete = models.BooleanField(default=False)
    snapshot = models.CharField(max_length=128, blank=True)
    error = models.CharField(max_length=60, blank=True)


class Checkpoint(models.Model):
    source = models.ForeignKey(Source, on_delete=models.CASCADE)
    scope = models.CharField(max_length=100)
    authoritative = models.BooleanField()
    generation = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True)
    latest = models.ForeignKey(SyncRun, on_delete=models.SET_NULL, null=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["source", "scope", "authoritative"], name="checkpoint_scope"
            ),
        )


class MergeLog(models.Model):
    posting = models.ForeignKey(Posting, on_delete=models.CASCADE)
    previous = models.UUIDField(null=True)
    target = models.UUIDField()
    reason = models.CharField(max_length=64)
    created = models.DateTimeField(auto_now_add=True)


class SearchSession(models.Model):
    """Search conditions and the last public web results for this session."""

    id = models.UUIDField(primary_key=True, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE
    )
    browser = models.CharField(max_length=64, blank=True)
    scope = models.CharField(max_length=12)
    title = models.CharField(max_length=200)
    name = models.CharField(max_length=40, blank=True)
    spec = models.JSONField(null=True)
    undo = models.JSONField(default=list)
    revision = models.PositiveIntegerField()
    stamp = models.CharField(max_length=32)
    online = models.BooleanField()
    web_snapshot = models.JSONField(null=True)
    web_at = models.DateTimeField(null=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created", "-id")
        indexes = (
            models.Index(fields=["owner", "-created"], name="sessions_by_member"),
            models.Index(fields=["browser", "-created"], name="sessions_by_browser"),
        )
        constraints = (
            models.CheckConstraint(
                condition=models.Q(owner__isnull=False, browser="")
                | (models.Q(owner__isnull=True) & ~models.Q(browser="")),
                name="session_one_owner",
            ),
        )

    @property
    def label(self) -> str:
        return self.name or self.title

    @property
    def root(self) -> str:
        return f"/s/{self.pk}/"


class AgentTask(models.Model):
    """The session is the sole owner. Deleting it also erases research data."""

    session = models.OneToOneField(
        SearchSession, primary_key=True, on_delete=models.CASCADE, related_name="agent"
    )
    status = models.CharField(max_length=16, default="running")
    revision = models.PositiveIntegerField(default=1)
    plan = models.JSONField(default=dict)
    question = models.CharField(max_length=240, blank=True)
    reason = models.CharField(max_length=160, blank=True)
    started = models.DateTimeField(default=timezone.now)
    pages = models.PositiveSmallIntegerField(default=0)
    stats = models.JSONField(default=dict)


class AgentStep(models.Model):
    task = models.ForeignKey(AgentTask, on_delete=models.CASCADE, related_name="steps")
    revision = models.PositiveIntegerField()
    action = models.CharField(max_length=40)
    summary = models.CharField(max_length=200)
    created = models.DateTimeField(auto_now_add=True)


class DiscoveredSource(models.Model):
    """A navigation candidate, never a grant for catalog ingestion."""

    task = models.ForeignKey(AgentTask, on_delete=models.CASCADE, related_name="links")
    url = models.URLField(max_length=1200)
    title = models.CharField(max_length=160)
    visited = models.BooleanField(default=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["task", "url"], name="agent_link"),
        )


class AgentEvidence(models.Model):
    source = models.OneToOneField(
        DiscoveredSource, on_delete=models.CASCADE, related_name="evidence"
    )
    title = models.CharField(max_length=200)
    excerpts = models.JSONField(default=list)
    checked = models.DateTimeField(default=timezone.now)


class SavedSearch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    scope = models.CharField(max_length=12)
    spec = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    due = models.DateTimeField(null=True, db_index=True)


class ReviewCursor(models.Model):
    saved = models.ForeignKey(
        SavedSearch, on_delete=models.CASCADE, related_name="cursors"
    )
    source = models.ForeignKey(Source, on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    run = models.PositiveBigIntegerField(default=0)
    success = models.DateTimeField(null=True)
    blocked = models.BooleanField(default=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["saved", "source"], name="review_cursor"),
        )


class SeenJob(models.Model):
    saved = models.ForeignKey(
        SavedSearch, on_delete=models.CASCADE, related_name="seen"
    )
    posting = models.ForeignKey(Posting, on_delete=models.CASCADE)
    batch = models.PositiveIntegerField()
    state = models.CharField(max_length=12)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["saved", "posting"], name="seen_posting"),
        )


class Notice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    saved = models.ForeignKey(
        SavedSearch, on_delete=models.CASCADE, related_name="notices"
    )
    revision = models.PositiveIntegerField()
    posting = models.ForeignKey(Posting, on_delete=models.CASCADE)
    opportunity = models.UUIDField()
    batch = models.PositiveIntegerField()
    kind = models.CharField(max_length=12)
    created = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["saved", "revision", "opportunity", "batch", "kind"],
                name="once_per_opening",
            ),
        )


class Marker(models.Model):
    class Kind(models.TextChoices):
        FAVORITE = "favorite", "收藏"
        EXPIRED = "expired", "岗位失效"
        FIELD = "field", "字段错误"
        DUPLICATE = "duplicate", "重复"
        IRRELEVANT = "irrelevant", "无关"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    posting = models.ForeignKey(Posting, on_delete=models.CASCADE)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["owner", "posting", "kind"], name="marker_kind"
            ),
        )


class WebFavorite(models.Model):
    """A browser or account bookmark independent of search history and local postings."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE
    )
    browser = models.CharField(max_length=64, blank=True)
    url = models.URLField(max_length=1200)
    title = models.TextField()
    company = models.TextField(blank=True)
    location = models.TextField(blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["owner", "url"], name="web_favorite_owner_url"
            ),
            models.UniqueConstraint(
                fields=["browser", "url"],
                condition=models.Q(owner__isnull=True),
                name="web_favorite_browser_url",
            ),
            models.CheckConstraint(
                condition=models.Q(owner__isnull=False, browser="")
                | (models.Q(owner__isnull=True) & ~models.Q(browser="")),
                name="web_favorite_one_owner",
            ),
        )
