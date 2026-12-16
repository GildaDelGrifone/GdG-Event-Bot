"""The error /event_edit_* editors raise for an invalid value (bot.service.edits, bot.service.reminder_edits)."""


class EditInputError(Exception):
    """Invalid /event_edit_* value; `reply` is shown to the admin."""
    def __init__(self, reply, parse_mode=None):
        super().__init__(reply)
        self.reply = reply
        self.parse_mode = parse_mode
