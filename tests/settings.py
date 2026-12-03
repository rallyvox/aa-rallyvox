"""测试用 Django 设置:直接沿用 AA 4.x 项目模板的基础设置,换成内存 SQLite 与本地缓存,并装上 allianceauth-blacklist。"""
from allianceauth.project_template.project_name.settings.base import *  # noqa: F401,F403

SECRET_KEY = "aa-rallyvox-tests"
DEBUG = False
INSTALLED_APPS += ["blacklist", "aa_rallyvox"]  # noqa: F405
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
# AA 启动时就要连 Redis(任务统计、celery_once 锁),测试里用 fakeredis 顶替真实 Redis
CACHES = {"default": {"BACKEND": "django_redis.cache.RedisCache", "LOCATION": "redis://localhost:6379/1",
                      "OPTIONS": {"CONNECTION_POOL_KWARGS": {"connection_class": __import__("fakeredis").FakeRedisConnection}}}}
SESSION_ENGINE = "django.contrib.sessions.backends.db"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
SITE_NAME = "Test Auth"
SITE_URL = "https://auth.example.com"
ESI_SSO_CLIENT_ID = "test"
ESI_SSO_CLIENT_SECRET = "test"
ESI_SSO_CALLBACK_URL = "https://auth.example.com/sso/callback"
ESI_USER_CONTACT_EMAIL = "test@example.com"
LOGGING = None

RALLYVOX_BASE_URL = "https://voice.example.com"
RALLYVOX_BOT_TOKEN = "rvx_bot_test"
# 测试不跑 collectstatic,模板里的静态文件按普通存储解析
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
