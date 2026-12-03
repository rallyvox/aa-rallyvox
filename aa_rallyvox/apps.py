from django.apps import AppConfig

from . import __version__


class RallyVoxConfig(AppConfig):
    name = "aa_rallyvox"
    label = "aa_rallyvox"
    verbose_name = f"RallyVox v{__version__}"
    default_auto_field = "django.db.models.AutoField"
