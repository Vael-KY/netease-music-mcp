"""A private-message backup of what the AI said in the room.

NetEase's app shows a room chat message only if the room is on screen when it arrives: one that comes
while the app is in the background flashes as a pop-up and is gone. So every so often (an hour by
default) the AI's account also sends her a private message with everything it said in the room since
the last one. Nothing said, nothing sent. Kept in a small file, so a restart loses nothing.
"""
import json
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

MAX_PRIVATE_TEXT = 500   # NetEase's limit for one private message
RETRY_S = 300            # after a failed send, wait this long before trying again
HEADER = '（一起听里说过的话，备份一份）'


def compose(lines, limit=MAX_PRIVATE_TEXT):
    """[(time, text)] -> [(private message, lines finished by it)], each message within the limit,
    the header on the first. A line too long for one message is cut across several."""
    parts, cur, done = [], HEADER, 0
    for i, (t, text) in enumerate(lines):
        line = time.strftime('%H:%M', time.localtime(t)) + ' ' + ' '.join(str(text).split())
        while line:
            room = limit - (len(cur) + 1 if cur else 0)
            if len(line) <= room:
                cur = (cur + '\n' if cur else '') + line
                line = ''
            elif room >= 40 and (len(line) > limit or cur == HEADER):   # never a header alone; a line
                # that fits no message whole fills this one up
                cur = (cur + '\n' if cur else '') + line[:room]
                line = line[room:]
            else:
                parts.append((cur, done))
                cur = ''
        done = i + 1
    if cur and cur != HEADER:
        parts.append((cur, done))
    return parts


class RoomDigest:
    def __init__(self, path, every_s, send):
        self.path, self.every_s, self.send = path, every_s, send
        self.lock = threading.Lock()
        self.lines = []          # [(time, text)] said and not yet backed up
        self.not_before = 0.0    # after a failed send
        try:
            with open(path, encoding='utf-8') as f:
                self.lines = [tuple(x) for x in json.load(f).get('lines') or []]
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'lines': self.lines}, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            logger.warning("together digest: could not save (%s)", e)

    def add(self, text, now=None):
        text = str(text or '').strip()
        if not text:
            return
        with self.lock:
            self.lines.append((now or time.time(), text))
            self._save()

    def flush(self, to_uid, now=None):
        """Send the backup once the oldest line has waited a full period. True when it all went out."""
        now = now or time.time()
        with self.lock:
            if not self.lines or not to_uid or now < self.not_before or now - self.lines[0][0] < self.every_s:
                return False
            lines = list(self.lines)
        finished, ok = 0, True
        for text, done in compose(lines):
            try:
                self.send(to_uid, text)
            except Exception as e:
                logger.warning("together digest: private message failed: %s", e)
                self.not_before = now + RETRY_S
                ok = False
                break
            finished = done
        with self.lock:
            # lines added while sending, and lines not yet sent, stay for the next backup
            self.lines = self.lines[finished:]
            self._save()
        return ok
