"""The terminal's side of accounts with a key of their own: questions while signing in, and moving an account to one.

The sentences are those of the windows, in English (docs/v1/KEYS.md, section 10).
"""
import getpass
import threading

from account import keys
from account.moving import DONE, ELSEWHERE, FAILED, FIELD, UNKNOWN, check_fields
from account.sign_in import NEW_PASSWORD, Question
from cli.info import CustomDialog
from i18n import t


def _yes(question):
    try:
        return input(f"{question} (y/n) [n]: ").strip().lower() == "y"
    except EOFError:
        return False


def _patiently(action):
    """Runs it, and says after a second why it takes so long."""
    timer = threading.Timer(1, lambda: CustomDialog(t("account_making_key")).mainloop())
    timer.daemon = True
    timer.start()
    try:
        return action()
    finally:
        timer.cancel()


def ask_new_password(current):
    """Typed twice, or made here. None when the person gives up by leaving it empty."""
    while True:
        new = getpass.getpass("New password (Enter alone to make one, or type “cancel”): ")
        if new.strip().lower() == "cancel":
            return None
        if new:
            again = getpass.getpass(f"{t('account_new_password_again')}: ")
        else:
            new = again = keys.generate_password()
            CustomDialog(f"New password: {new}\n{t('account_password_made')}", msg_type="info").mainloop()
        wrong = check_fields(current, new, again)
        if wrong is None:
            if keys.is_easy_to_mistype(new):
                CustomDialog(t("account_easy_to_mistype"), msg_type="warning").mainloop()
            return new
        CustomDialog(t(f"account_field.{wrong[1]}"), msg_type="error").mainloop()


def answer_questions(result, answer):
    """`result` of a sign-in; `answer` goes on with what the person says. Returns the result without a question."""
    while isinstance(result, Question):
        if result.kind == NEW_PASSWORD:
            problem = result.failure or (t(f"account_field.{result.error}") if result.error else "")
            if problem:
                CustomDialog(problem, msg_type="error").mainloop()
            else:
                CustomDialog(t("account_ask.new_password"), msg_type="warning").mainloop()
            # What was typed as the present password is looked at by the sign-in itself.
            value = ask_new_password("\0")
        else:
            CustomDialog(t(f"account_ask.{result.kind}"), msg_type="warning").mainloop()
            value = True if _yes(t(f"account_yes.{result.kind}") + "?") else None
        result = _patiently(lambda: answer(value))
    return result


def move(mover):
    """The whole of it, from the question to the result. On the thread of the menu."""
    CustomDialog(f"{t('account_move_title')}\n{t('account_move_text')}", msg_type="info").mainloop()
    if not _yes(t("account_move_now") + "?"):
        return
    try:
        while True:
            current = getpass.getpass(f"{t('account_current_password')}: ")
            if not current:
                return
            new = ask_new_password(current)
            if new is None:
                return
            result = _patiently(lambda: mover.move(current, new))
            while result["state"] == UNKNOWN:
                CustomDialog(t("account_move_unknown"), msg_type="warning").mainloop()
                if not _yes(t("retry") + "?"):
                    return
                result = _patiently(mover.ask_again)
            if result["state"] == DONE:
                CustomDialog(t("account_moved_earlier" if result.get("earlier") else "account_moved"), msg_type="success").mainloop()
                return
            if result["state"] == ELSEWHERE:
                CustomDialog(t("account_moved_elsewhere"), msg_type="warning").mainloop()
                return
            text = t(f"account_field.{result['error']}") if result["state"] == FIELD else result["text"]
            CustomDialog(text, msg_type="error").mainloop()
            if result["state"] == FAILED:
                return
    except EOFError:
        return
    finally:
        mover.forget()
