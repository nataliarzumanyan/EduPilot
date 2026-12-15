import os
import shutil
import tempfile

from bot import TelegramError


class FakeAPI:
    """Records everything the bot says; `files` maps Telegram file_id -> local path to 'download'."""
    def __init__(self):
        self.messages, self.documents, self.files = [], [], {}

    def send_message(self, chat_id, text, reply_markup=None):
        self.messages.append(text)

    def send_document(self, chat_id, filename, content, caption=""):
        self.documents.append((filename, content))

    def answer_callback(self, cb_id):
        pass

    def download_file(self, file_id, dest):
        if file_id not in self.files:
            raise TelegramError("missing")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy(self.files[file_id], dest)

    def last(self, n=1):
        return "\n".join(self.messages[-n:])

    def all(self):
        return "\n".join(self.messages)


def tmpdir():
    return tempfile.mkdtemp(prefix="atb_")
