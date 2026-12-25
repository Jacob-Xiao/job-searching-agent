from django.apps import AppConfig
from django.contrib.auth.signals import user_logged_in


class JobsConfig(AppConfig):
    name = "jobs"

    def ready(self) -> None:
        from .favorites import merge_on_login

        user_logged_in.connect(merge_on_login)
