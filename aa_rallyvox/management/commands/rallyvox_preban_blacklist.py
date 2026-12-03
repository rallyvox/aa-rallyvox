"""把 allianceauth-blacklist 里被拉黑的角色批量预拉黑到 RallyVox(POST /api/v1/bans),没进过语音的间谍也进不来。"""
import time

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from aa_rallyvox.api import RallyVoxClient, RallyVoxError

REASON = "Alliance Auth blacklist"


class Command(BaseCommand):
    help = "Pre-ban every blacklisted character from allianceauth-blacklist in RallyVox."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only list the characters that would be banned.")

    def handle(self, *args, dry_run=False, **options):
        if not apps.is_installed("blacklist"):
            raise CommandError("allianceauth-blacklist is not installed.")
        from blacklist.models import EveNote

        notes = EveNote.objects.filter(blacklisted=True)
        api = RallyVoxClient()
        known = {key for ban in api.bans() for key in ban["externalIds"]}
        characters = list(notes.filter(eve_catagory="character").order_by("eve_name"))
        todo = [note for note in characters if f"eve:{note.eve_id}" not in known]
        already = len(characters) - len(todo)
        skipped = notes.exclude(eve_catagory="character").count()
        banned = 0
        for note in todo:
            if dry_run:
                self.stdout.write(f"Would ban {note.eve_name} ({note.eve_id})")
                continue
            while True:
                try:
                    api.ban_character(note.eve_id, note.eve_name, REASON)
                    banned += 1
                    break
                except RallyVoxError as error:
                    # 令牌限 60 次 / 分钟:黑名单很长时等一分钟接着来
                    if error.code == "err.botRate":
                        self.stdout.write("Rate limit reached, waiting 60 seconds...")
                        time.sleep(60)
                        continue
                    # 已是 OW / VP / MA 的成员不能被 Bot 拉黑,交给管理员手动处理
                    if error.code == "err.botProtectedRole":
                        self.stderr.write(f"Skipped {note.eve_name} ({note.eve_id}): protected role in RallyVox, ban them by hand.")
                        break
                    raise
        if dry_run:
            self.stdout.write(f"{len(todo)} characters would be banned; {already} already on the RallyVox ban list.")
        else:
            self.stdout.write(self.style.SUCCESS(f"Banned {banned} characters; {already} were already on the RallyVox ban list."))
        if skipped:
            self.stdout.write(f"{skipped} corporation / alliance entries were not pre-banned: RallyVox bans characters. "
                              "Members of those entities are banned when Alliance Auth revokes their access.")
