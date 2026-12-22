"""A single explicit send intent, never an automatic retry."""
class SendIntent:
    def __init__(self):
        self.value=None

    def request(self, peer, text):
        if self.value is not None or not peer or not text.strip() or len(text.encode("utf-8"))>8000:
            return False
        self.value=(peer,text)
        return True

    def cancel(self):
        self.value=None

    def take(self, peer, connected, closing):
        value=self.value
        self.value=None
        if value and connected and not closing and value[0]==peer:
            return value[1]
        return None
